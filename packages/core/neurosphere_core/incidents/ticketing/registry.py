"""Ticket system registry (PRP-133 item 2).

One row per ticket system NeuroSphere knows about, with the status its verification file
supports. GitHub Issues is built (docs/connectors/verification/github-issues.md); ServiceNow and
Jira are ``not_built`` with the reason their verification file records. Whether GitHub Issues is
AVAILABLE in a deployment is a separate question: the connector must also be registered as a
write target (configured, verified host, inside the deployment's cloud).
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal

from neurosphere_core.errors import CapabilityUnavailableError

__all__ = [
    "GITHUB_ISSUES",
    "GITHUB_ISSUES_CONNECTOR",
    "JIRA",
    "SERVICENOW",
    "TICKET_CREATE_KIND",
    "TICKET_ENTITY_TYPE",
    "TICKET_SYSTEMS",
    "TICKET_SYSTEM_NOT_BUILT",
    "TICKET_SYSTEM_UNKNOWN",
    "TicketSystem",
    "TicketSystemName",
    "TicketSystemRegistry",
]

TicketSystemName = Literal["github_issues", "servicenow", "jira"]

TICKET_CREATE_KIND: Final = "ticket_create"
#: Target entity type of a ``ticket_create`` intent: the incident the ticket is for.
TICKET_ENTITY_TYPE: Final = "incident"
#: Manifest name of the GitHub Issues write connector (``ACTION_CONNECTORS["ticket_create"]``).
GITHUB_ISSUES_CONNECTOR: Final = "github-issues"

GITHUB_ISSUES: Final = "github_issues"
SERVICENOW: Final = "servicenow"
JIRA: Final = "jira"

TICKET_SYSTEM_NOT_BUILT: Final = "ticket_system_not_built"
TICKET_SYSTEM_UNKNOWN: Final = "ticket_system_unknown"


@dataclass(frozen=True, slots=True)
class TicketSystem:
    system: TicketSystemName
    display_name: str
    status: Literal["built", "not_built"]
    #: Why it is not built (from the verification file); ``None`` when built.
    reason: str | None
    verification_file: str
    #: Write connector manifest name when built.
    connector: str | None


TICKET_SYSTEMS: Final = MappingProxyType(
    {
        GITHUB_ISSUES: TicketSystem(
            system="github_issues",
            display_name="GitHub Issues",
            status="built",
            reason=None,
            verification_file="docs/connectors/verification/github-issues.md",
            connector=GITHUB_ISSUES_CONNECTOR,
        ),
        SERVICENOW: TicketSystem(
            system="servicenow",
            display_name="ServiceNow",
            status="not_built",
            reason=(
                "OAuth details and incident create role not verified "
                "(docs/connectors/verification/servicenow.md)"
            ),
            verification_file="docs/connectors/verification/servicenow.md",
            connector=None,
        ),
        JIRA: TicketSystem(
            system="jira",
            display_name="Jira",
            status="not_built",
            reason=(
                "no service credential option and no residency facts verified "
                "(docs/connectors/verification/jira.md)"
            ),
            verification_file="docs/connectors/verification/jira.md",
            connector=None,
        ),
    }
)


class TicketSystemRegistry:
    """Read-only view over :data:`TICKET_SYSTEMS`."""

    def rows(self) -> tuple[TicketSystem, ...]:
        return tuple(TICKET_SYSTEMS[name] for name in sorted(TICKET_SYSTEMS))

    def get(self, system: str) -> TicketSystem | None:
        return TICKET_SYSTEMS.get(system)

    def require_built(self, system: str) -> TicketSystem:
        """The row for a built system; otherwise 409 with the recorded reason (advisory)."""
        row = TICKET_SYSTEMS.get(system)
        if row is None:
            raise CapabilityUnavailableError(TICKET_SYSTEM_UNKNOWN, "unknown ticket system")
        if row.status != "built":
            raise CapabilityUnavailableError(
                TICKET_SYSTEM_NOT_BUILT, f"{row.display_name} is not built: {row.reason}"
            )
        return row
