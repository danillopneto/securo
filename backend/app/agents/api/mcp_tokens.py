"""Mint long-lived MCP tokens for external agents.

Lets a logged-in user generate a JWT they can paste into Claude Desktop,
n8n, or any other MCP client. The token is signed with the same
`AGENTS_MCP_JWT_SECRET` the internal runtime uses, scoped to the calling
user AND their active workspace, with a configurable TTL (default 90
days) and an `ext: true` claim. The MCP server re-checks membership and
role on every call, so removing or demoting the user takes effect before
the token expires.

External tokens are bound to one workspace at creation time. Users with
multiple workspaces issue one token per workspace (they switch contexts
in the UI before issuing) so external agents always land in a
predictable tenant.

Follows the AGENTS_ENABLED master switch: when agents are off, the
router isn't mounted at all so the endpoint 404s.
"""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator

from app.agents.config import get_agent_settings
from app.agents.mcp.auth import mint_token
from app.agents.services import mcp_token_service
from app.core.workspace_context import WorkspaceContext, current_writable_workspace

router = APIRouter(prefix="/api/agents/mcp-tokens", tags=["agents"])


class McpTokenCreate(BaseModel):
    # Reading is the default: a token that can also change data is asked for.
    read_only: bool = True
    # With `read_only` false, the only tools that change data the token gets
    # (ADR F0044). Left out, it gets all of them.
    change_tools: Optional[list[Annotated[str, Field(max_length=100)]]] = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _one_limit(self) -> "McpTokenCreate":
        if self.read_only and self.change_tools is not None:
            raise ValueError("A read-only token takes no tools that change data")
        return self


class McpChangeTools(BaseModel):
    tools: list[str]


@router.get("/change-tools", response_model=McpChangeTools)
async def list_change_tools(ctx: WorkspaceContext = Depends(current_writable_workspace)) -> McpChangeTools:
    """The tools that change data, for the person to choose a new token's from."""
    return McpChangeTools(tools=mcp_token_service.change_tools(ctx.workspace))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_mcp_token(
    body: McpTokenCreate | None = None,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
):
    """Mint a long-lived MCP token for an external client.

    Write-gated because of what the token can do, not because minting
    writes a row. It carries (user, workspace) to the MCP server, whose
    tool set includes `propose_create_transaction`, `propose_create_budget`
    and friends — all of which persist. Handing a read-only member a
    credential that writes would route around the gate the HTTP API
    enforces. A token is read-only unless `read_only` is false (ADR F0037),
    and then `change_tools` can name the only ones it gets (ADR F0044).
    """
    s = get_agent_settings()
    read_only = body.read_only if body is not None else True
    change_tools = body.change_tools if body is not None else None
    if change_tools is not None:
        try:
            change_tools = mcp_token_service.check_change_tools(ctx.workspace, change_tools)
        except mcp_token_service.UnknownChangeTool as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    ttl_seconds = max(s.mcp_external_ttl_days, 1) * 86400
    token = mint_token(
        user_id=ctx.user_id,
        workspace_id=ctx.workspace.id,
        ttl_seconds=ttl_seconds,
        external=True,
        read_only=read_only,
        change_tools=change_tools,
    )
    return {
        "token": token,
        "expires_in_seconds": ttl_seconds,
        "expires_in_days": s.mcp_external_ttl_days,
        "read_only": read_only,
        "change_tools": change_tools,
        "workspace_id": str(ctx.workspace.id),
        "workspace_name": ctx.workspace.name,
    }
