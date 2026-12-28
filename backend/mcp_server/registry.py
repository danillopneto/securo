"""Tool registry for the MCP server.

Each tool is a Python coroutine registered via the @tool decorator. The
registry holds (name → ToolSpec) for /mcp's `tools/list` and `tools/call`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from mcp_server.auth import CallContext


ToolHandler = Callable[..., Awaitable[Any]]


class ToolInputError(ValueError):
    """A tool refused an argument value it does not know.

    Expected, not a bug: the model sent something the schema did not hold it
    to. The server reports it as a tool result and logs it without a
    traceback, unlike a handler that crashes.
    """


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema (object)
    handler: ToolHandler
    # Optional. When True, the tool produces a preview (no DB writes); the
    # frontend asks the user to confirm before applying. Drives UI hints.
    is_proposal: bool = False
    # Only for apps outside Securo: its own chat has no card to apply it from.
    external_only: bool = False
    tags: list[str] = field(default_factory=list)


REGISTRY: dict[str, ToolSpec] = {}


def tool(
    name: str,
    *,
    description: str,
    parameters: dict[str, Any],
    is_proposal: bool = False,
    external_only: bool = False,
    tags: list[str] | None = None,
) -> Callable[[ToolHandler], ToolHandler]:
    """Decorator. The handler must be an async function with signature
    `async def handler(session: AsyncSession, ctx: CallContext, **kwargs)`.
    """
    def deco(fn: ToolHandler) -> ToolHandler:
        if name in REGISTRY:
            raise RuntimeError(f"duplicate tool registration: {name}")
        REGISTRY[name] = ToolSpec(
            name=name,
            description=description,
            parameters=parameters,
            handler=fn,
            is_proposal=is_proposal,
            external_only=external_only,
            tags=list(tags or []),
        )
        return fn
    return deco


def list_tools(*, legacy: bool = True, ctx: CallContext | None = None) -> list[dict[str, Any]]:
    """MCP tool list payload, in registration order (the spec asks for a
    deterministic order so clients can cache the list).

    Securo's per-tool extras travel under a vendor-prefixed `_meta` key, the
    place the spec gives them. Legacy responses also keep the old top-level
    `_securo` object: during a rolling deploy the backend's agent runtime can
    briefly be one version behind the mcp-server, and it read that field.
    Modern responses leave it out, since `Tool` defines no such property.

    With `ctx`, the tools its token can't call are left out.
    """
    from mcp_server.protocol import TOOL_META_KEY, tool_annotations

    out: list[dict[str, Any]] = []
    for s in REGISTRY.values():
        if ctx is not None and s.external_only and not ctx.external:
            continue
        if ctx is not None and not ctx.may_use(s.name, is_proposal=s.is_proposal):
            continue
        extras = {"is_proposal": s.is_proposal, "tags": s.tags}
        item: dict[str, Any] = {
            "name": s.name,
            "description": s.description,
            "inputSchema": s.parameters,
            "annotations": tool_annotations(s.name, is_proposal=s.is_proposal),
            "_meta": {TOOL_META_KEY: extras},
        }
        if legacy:
            item["_securo"] = extras
        out.append(item)
    return out


async def _require_tool_module(session: AsyncSession, workspace_id: Any, name: str) -> None:
    """Refuse a tool whose module the workspace does not have, as its routes do."""
    from app.models.workspace import Workspace
    from app.services.module_service import resolve_modules
    from mcp_server.auth import ToolAccessDenied
    from mcp_server.tool_modules import TOOL_MODULES

    module = TOOL_MODULES.get(name)
    if module is None:
        return
    workspace = await session.get(Workspace, workspace_id)
    if workspace is None or module.value not in resolve_modules(workspace):
        raise ToolAccessDenied("This tool isn't available in this workspace.")


async def call_tool(
    session: AsyncSession,
    ctx: CallContext,
    name: str,
    arguments: dict[str, Any] | None,
) -> Any:
    spec = REGISTRY.get(name)
    if spec is None:
        raise KeyError(f"unknown tool: {name}")
    from app.core.app_clock import use_timezone
    from app.core.row_security import bind_workspace
    from app.services.collection_scope import load_scope
    from mcp_server.auth import ToolAccessDenied, authorize_call
    from mcp_server.tools._collection import say_coverage

    # Membership and role are re-read on every call: the token alone does
    # not prove the user still belongs to the workspace it names.
    workspace_id = await authorize_call(session, ctx)
    await _require_tool_module(session, workspace_id, name)
    if spec.external_only and not ctx.external:
        raise ToolAccessDenied("This tool is only for apps outside Securo.")
    if ctx.read_only and spec.is_proposal:
        raise ToolAccessDenied("This token can only read, so it can't propose or apply changes.")
    if not ctx.may_use(name, is_proposal=spec.is_proposal):
        raise ToolAccessDenied("This token was not given this tool. Its person chooses the tools when creating a token.")
    if ctx.external and (arguments or {}).get("apply") and not ctx.can_write:
        if ctx.suspended:
            raise ToolAccessDenied("This workspace is suspended, so changes can't be applied.")
        if ctx.closing:
            raise ToolAccessDenied("This account is being closed, so changes can't be applied.")
        raise ToolAccessDenied("Your role in this workspace is read-only, so changes can't be applied.")
    await bind_workspace(session, workspace_id, None if ctx.external else ctx.user_id)
    if ctx.collection_id is not None:
        ctx.collection = await load_scope(session, workspace_id, ctx.collection_id)
        if ctx.collection is None:
            # Never answered with every account instead: the person would read
            # the numbers as the collection's.
            raise ToolAccessDenied("The collection selected in the app no longer exists.")
    async with use_timezone(session, workspace_id):
        result = await spec.handler(session=session, ctx=ctx, **(arguments or {}))
    return say_coverage(ctx, name, result)
