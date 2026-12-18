"""Subject ids the tool-call guard decides about (PRP-113 clarification 4).

* A built-in NeuroSphere tool (copilot or MCP server tool) is
  ``<cloud>:<customer>:neurosphere:tool:<tool name>``. When an administrator registers a catalog
  ``Tool`` entity under that id (with ``reads`` / ``writes`` edges), the guard sees its catalog
  facts; otherwise it is an unregistered subject. Built-in tools are product code: no rule
  kind that binds to these points asks for registration.
* An external MCP server is ``<cloud>:<customer>:neurosphere:mcp_server:<server id>``
  (registered servers carry no domain and no link to a catalog ``McpServer`` entity yet); one
  of its tools is ``<cloud>:<customer>:neurosphere:tool:<server id>/<tool name>``.

Names are folded to the canonical-id charset (lowercase ``[a-z0-9._/=-]``); anything else
becomes ``-``. Two names that fold to the same id share bindings (documented in the runbook).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "SOURCE",
    "GuardSubject",
    "builtin_tool_subject",
    "external_tool_subject",
    "fold_name",
]

#: Source segment of every derived id.
SOURCE: Final = "neurosphere"
_MAX_NAME: Final = 200
_UNSAFE: Final = re.compile(r"[^a-z0-9._/=-]")


def fold_name(name: str) -> str:
    """``name`` in the canonical-id charset, bounded; never empty."""
    folded = _UNSAFE.sub("-", name.strip().lower())[:_MAX_NAME]
    return folded or "unnamed"


@dataclass(frozen=True, slots=True)
class GuardSubject:
    """One guarded call's subjects. ``label`` is the tool name shown in counts and records."""

    tool_id: str | None
    mcp_server_id: str | None
    label: str
    entity_type: Literal["tool", "mcp_server"]

    @property
    def ids(self) -> frozenset[str]:
        """The canonical ids a binding ``target`` may name."""
        return frozenset(i for i in (self.tool_id, self.mcp_server_id) if i is not None)

    @property
    def primary_id(self) -> str:
        """The id the audit record names (the tool, else the server)."""
        return self.tool_id or self.mcp_server_id or ""


def builtin_tool_subject(cloud: str, customer_id: str, tool_name: str) -> GuardSubject:
    """Subject of a NeuroSphere tool (copilot ``tool_call`` or MCP server ``mcp_server``)."""
    name = fold_name(tool_name)
    return GuardSubject(
        tool_id=f"{cloud}:{customer_id}:{SOURCE}:tool:{name}",
        mcp_server_id=None,
        label=name,
        entity_type="tool",
    )


def external_tool_subject(
    cloud: str, customer_id: str, server_id: str, tool_name: str
) -> GuardSubject:
    """Subject of an outbound call to a registered external MCP server (``mcp_client``)."""
    server = fold_name(server_id)
    tool = fold_name(tool_name).replace("/", "-")
    return GuardSubject(
        tool_id=f"{cloud}:{customer_id}:{SOURCE}:tool:{server}/{tool}",
        mcp_server_id=f"{cloud}:{customer_id}:{SOURCE}:mcp_server:{server}",
        label=f"{server}/{tool}",
        entity_type="tool",
    )
