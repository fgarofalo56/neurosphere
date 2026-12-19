"""Which signals were verified and built (docs/connectors/verification/m365-copilot.md)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

__all__ = ["AGENT_INVENTORY", "AUDIT_INTERACTIONS", "SIGNALS", "USAGE_REPORTS", "Signal"]

USAGE_REPORTS: Final = "usage_reports"
AGENT_INVENTORY: Final = "agent_inventory"
AUDIT_INTERACTIONS: Final = "audit_interactions"


@dataclass(frozen=True, slots=True)
class Signal:
    name: str
    status: Literal["built", "not_built"]
    note: str


SIGNALS: Final = (
    Signal(USAGE_REPORTS, "built", "Graph v1.0 usage report, Commercial only"),
    Signal(
        AGENT_INVENTORY,
        "not_built",
        "agent inventory: not available. The Power Platform inventory API is delegated-user "
        "only (403 for service principals and managed identities); the Azure Resource Graph "
        "PowerPlatformResources path with a service principal is OPEN",
    ),
    Signal(
        AUDIT_INTERACTIONS,
        "built",
        "Management Activity API Audit.General CopilotInteraction, counts only; Government OPEN",
    ),
)
