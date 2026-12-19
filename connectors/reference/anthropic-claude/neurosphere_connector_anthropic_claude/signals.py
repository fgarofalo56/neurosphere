"""Which signals were verified and built (docs/connectors/verification/anthropic-claude.md)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "AUDIT_EVENTS",
    "CLAUDE_CODE",
    "COMPLIANCE_COUNTS",
    "CONTENT",
    "COST",
    "ENTERPRISE_CLAUDE_CODE",
    "INVENTORY",
    "SIGNALS",
    "USAGE",
    "Signal",
]

USAGE: Final = "usage"
COST: Final = "cost"
INVENTORY: Final = "workspace_and_key_inventory"
CLAUDE_CODE: Final = "claude_code_usage"
COMPLIANCE_COUNTS: Final = "compliance_activity_counts"
ENTERPRISE_CLAUDE_CODE: Final = "enterprise_claude_code_usage"
AUDIT_EVENTS: Final = "audit_events"
CONTENT: Final = "conversation_content"


@dataclass(frozen=True, slots=True)
class Signal:
    name: str
    status: Literal["built", "not_built"]
    note: str


SIGNALS: Final = (
    Signal(
        USAGE, "built", "Usage and Cost Analytics API (beta), daily tokens and requests by model"
    ),
    Signal(COST, "built", "Usage and Cost Analytics API (beta), daily USD cost by model"),
    Signal(INVENTORY, "built", "Admin API workspaces and API keys, Console organizations only"),
    Signal(CLAUDE_CODE, "built", "Claude Code Analytics API, daily organization-level aggregates"),
    Signal(
        COMPLIANCE_COUNTS,
        "built",
        "Compliance API Activity Feed, daily counts by activity type (opt-in)",
    ),
    Signal(
        ENTERPRISE_CLAUDE_CODE,
        "not_built",
        "Claude Code under claude.ai subscription sign-ins: the Claude Enterprise Analytics API "
        "was not verified (OPEN)",
    ),
    Signal(
        AUDIT_EVENTS,
        "not_built",
        "per-event audit records: not built. Activity Feed records are person-level; only daily "
        "counts by type are emitted",
    ),
    Signal(
        CONTENT,
        "not_built",
        "conversation content: never fetched. The Compliance API content endpoints are not called",
    ),
)
