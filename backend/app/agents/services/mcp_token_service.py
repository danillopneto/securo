"""What a token for an AI app outside Securo may be given (ADR F0037, ADR F0044)."""
from __future__ import annotations

from collections.abc import Iterable

from app.models.workspace import Workspace
from app.services.module_service import resolve_modules


class UnknownChangeTool(ValueError):
    """A name that is no tool that changes data in this workspace."""


def change_tools(workspace: Workspace) -> list[str]:
    """The tools that can change data in this workspace, by name."""
    # Here, not at the top: importing the tools registers all of them, which
    # only someone creating a token needs in the backend's process.
    import mcp_server.tools  # noqa: F401
    from mcp_server.registry import REGISTRY
    from mcp_server.tool_modules import TOOL_MODULES

    modules = resolve_modules(workspace)
    return sorted(
        name
        for name, spec in REGISTRY.items()
        if spec.is_proposal and (name not in TOOL_MODULES or TOOL_MODULES[name].value in modules)
    )


def check_change_tools(workspace: Workspace, chosen: Iterable[str]) -> list[str]:
    """The chosen names, once each. Refuses one that is not offered."""
    names = sorted(set(chosen))
    unknown = sorted(set(names) - set(change_tools(workspace)))
    if unknown:
        raise UnknownChangeTool(f"Not a tool that changes data here: {', '.join(unknown)}")
    return names
