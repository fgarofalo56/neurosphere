"""Ticketing for incidents (PRP-133): fixed template, guard, diff, registry and linker.

A ``ticket_create`` action carries an incident to a ticket system through the one action
executor. This package is connector-agnostic: the GitHub Issues write connector lives in
``connectors/reference/github-issues``. :mod:`.linker` is imported on demand (it pulls in the
incident service).
"""

from __future__ import annotations

from neurosphere_core.incidents.ticketing.draft import (
    EntityVisibility,
    build_ticket_plan,
    filter_entities,
)
from neurosphere_core.incidents.ticketing.guard import (
    DETECTOR_ERROR,
    TICKET_BODY_REJECTED,
    TicketBodyGuard,
    TicketBodyRejectedError,
)
from neurosphere_core.incidents.ticketing.intent import (
    TICKET_DIFF_INVALID,
    UNDO_STATEMENT,
    TicketPlan,
    body_digest,
    plan_from_diff,
    ticket_diff,
    ticket_target_version,
)
from neurosphere_core.incidents.ticketing.registry import (
    GITHUB_ISSUES,
    GITHUB_ISSUES_CONNECTOR,
    JIRA,
    SERVICENOW,
    TICKET_CREATE_KIND,
    TICKET_ENTITY_TYPE,
    TICKET_SYSTEM_NOT_BUILT,
    TICKET_SYSTEM_UNKNOWN,
    TICKET_SYSTEMS,
    TicketSystem,
    TicketSystemName,
    TicketSystemRegistry,
)
from neurosphere_core.incidents.ticketing.render import (
    MARKER_LINE_PREFIX,
    MAX_ENTITIES,
    MAX_LINKS,
    TEMPLATE_VERSION,
    TicketDraft,
    TicketFacts,
    TicketLinkFact,
    facts_for,
    marker_for,
    render_ticket,
    rollback_comment,
)

__all__ = [
    "DETECTOR_ERROR",
    "GITHUB_ISSUES",
    "GITHUB_ISSUES_CONNECTOR",
    "JIRA",
    "MARKER_LINE_PREFIX",
    "MAX_ENTITIES",
    "MAX_LINKS",
    "SERVICENOW",
    "TEMPLATE_VERSION",
    "TICKET_BODY_REJECTED",
    "TICKET_CREATE_KIND",
    "TICKET_DIFF_INVALID",
    "TICKET_ENTITY_TYPE",
    "TICKET_SYSTEMS",
    "TICKET_SYSTEM_NOT_BUILT",
    "TICKET_SYSTEM_UNKNOWN",
    "UNDO_STATEMENT",
    "EntityVisibility",
    "TicketBodyGuard",
    "TicketBodyRejectedError",
    "TicketDraft",
    "TicketFacts",
    "TicketLinkFact",
    "TicketPlan",
    "TicketSystem",
    "TicketSystemName",
    "TicketSystemRegistry",
    "body_digest",
    "build_ticket_plan",
    "facts_for",
    "filter_entities",
    "marker_for",
    "plan_from_diff",
    "render_ticket",
    "rollback_comment",
    "ticket_diff",
    "ticket_target_version",
]
