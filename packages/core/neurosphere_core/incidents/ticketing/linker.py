"""Record a verified ticket on its incident (PRP-133 item 4).

The ticket itself is created by the action executor (apply, then verify by reading the issue back
by the number apply returned). :class:`TicketLinker` turns a ``ticket_create`` intent that ended
``succeeded`` with a matched verify into a ``TicketRef`` on the incident, through PRP-132's
``IncidentService.link_ticket`` (``incident.manage`` on the incident's domain at execution time,
``If-Match``, audited before and after, timeline entry ``ticket_created``).

Checks, in order, before anything is written:

1. the incident is in one of the caller's readable domains (else the same 404
   ``incident_not_found`` as any foreign id, denial recorded) and the caller holds
   ``incident.manage`` on its domain (403 ``incident_permission_missing``, recorded);
2. the intent is a ``ticket_create`` in the incident's own domain whose target is this incident
   (else 404 ``ticket_intent_not_found``: a foreign or unrelated intent id looks missing);
3. the intent ``succeeded`` and its execution record says verify matched (else 409
   ``ticket_not_verified``), and the diff still parses as a rendered ticket.

Linking is idempotent: an incident that already holds a reference with this intent id is returned
unchanged. The reference's ``audit_id`` is the id of an ``incident.ticket_record`` audit record
written here (ids and a reason code only), so an auditor can follow incident, intent and audit.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_core.actions import StoredIntent
from neurosphere_core.audit import AuditContext, AuditRepository, build_after, domain_audit_chain_id
from neurosphere_core.audit.builders import make_subject
from neurosphere_core.auth.scope.permissions import Permission, permits
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    ForbiddenError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.incidents.lifecycle import check_editable
from neurosphere_core.incidents.models import (
    INCIDENT_ENTITY_TYPE,
    INCIDENT_PERMISSION_MISSING,
    PRECONDITION_REQUIRED,
    StoredIncident,
    TicketRef,
    format_ts,
    incident_canonical_id,
    invalid,
)
from neurosphere_core.incidents.service import DenialSink, IncidentService
from neurosphere_core.incidents.ticketing.intent import plan_from_diff
from neurosphere_core.incidents.ticketing.registry import GITHUB_ISSUES, TICKET_CREATE_KIND
from neurosphere_core.scope import IdentityScope

__all__ = [
    "OP_TICKET_RECORD",
    "TICKET_INTENT_NOT_FOUND",
    "TICKET_NOT_VERIFIED",
    "TicketLinker",
    "issue_number_of",
    "web_url_for",
]

TICKET_INTENT_NOT_FOUND: Final = "ticket_intent_not_found"
TICKET_NOT_VERIFIED: Final = "ticket_not_verified"
OP_TICKET_RECORD: Final = "incident.ticket_record"
_ISSUE_VERSION: Final = re.compile(r"^issue-([1-9][0-9]{0,11})$")
_GHE_API: Final = re.compile(r"^api\.([a-z0-9](?:[a-z0-9-]{0,62}))\.ghe\.com$")

Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def _no_denials(
    permission: str, reason: str, domain_id: str | None, resource_id: str | None
) -> None:
    return None


def _bare(etag: str) -> str:
    value = etag.strip().removeprefix("W/")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _require_if_match(current: str, given: str | None) -> None:
    if given is None or not given.strip():
        raise invalid(PRECONDITION_REQUIRED, "/If-Match", "this change needs If-Match")
    if _bare(current) != _bare(given):
        raise StaleVersionError("the record changed", reason="incident_document_modified")


def web_url_for(host: str, repository: str, number: int) -> str:
    """The issue's web link: github.com, ``<sub>.ghe.com`` or the Enterprise Server host."""
    if host == "api.github.com":
        web = "github.com"
    else:
        match = _GHE_API.fullmatch(host)
        web = f"{match.group(1)}.ghe.com" if match else host
    return f"https://{web}/{repository}/issues/{number}"


def issue_number_of(apply_result: dict[str, Any] | None) -> int | None:
    """The issue number the connector reported (``version_after`` = ``issue-<n>``)."""
    if not isinstance(apply_result, dict):
        return None
    value = apply_result.get("version_after")
    match = _ISSUE_VERSION.fullmatch(value) if isinstance(value, str) else None
    return int(match.group(1)) if match else None


class TicketLinker:
    def __init__(
        self, service: IncidentService, audit: AuditRepository, *, clock: Clock = _utc_now
    ) -> None:
        self._service = service
        self._audit = audit
        self._clock = clock

    async def manageable(
        self, scope: IdentityScope, incident_id: str, deny: DenialSink = _no_denials
    ) -> StoredIncident:
        """The incident if the caller may manage it now (404 foreign, 403 read-only)."""
        stored = await self._service.find(
            scope, incident_id, permission=Permission.INCIDENT_MANAGE, deny=deny
        )
        domain = stored.incident.domain_id.root
        if not permits(scope, Permission.INCIDENT_MANAGE, now=self._clock(), domain_id=domain):
            await deny(Permission.INCIDENT_MANAGE.value, INCIDENT_PERMISSION_MISSING, domain, None)
            raise ForbiddenError(
                "this operation needs `incident.manage`", reason=INCIDENT_PERMISSION_MISSING
            )
        return stored

    async def link(
        self,
        scope: IdentityScope,
        incident_id: str,
        load_intent: Callable[[str, str], Any],
        intent_id: str,
        *,
        if_match: str | None,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredIncident:
        """Append the verified ticket of ``intent_id``; ``load_intent(domain, intent_id)``."""
        stored = await self.manageable(scope, incident_id, deny)
        incident = stored.incident
        domain = incident.domain_id.root
        if any(ref.intent_id.root == intent_id for ref in incident.ticket_refs):
            return stored
        intent: StoredIntent | None = await load_intent(domain, intent_id)
        canonical = incident_canonical_id(
            incident.cloud.root, incident.customer_id.root, incident.incident_id.root
        )
        if (
            intent is None
            or intent.domain_id != domain
            or intent.customer_id != incident.customer_id.root
            or intent.intent.action_kind != TICKET_CREATE_KIND
            or intent.intent.target.canonical_id != canonical
        ):
            await deny(Permission.INCIDENT_MANAGE.value, TICKET_INTENT_NOT_FOUND, domain, None)
            raise NotFoundError("not found", reason=TICKET_INTENT_NOT_FOUND)
        execution = intent.execution
        number = issue_number_of(execution.apply_result if execution is not None else None)
        if (
            intent.state != "succeeded"
            or execution is None
            or execution.verify_matched is not True
            or number is None
        ):
            raise CapabilityUnavailableError(
                TICKET_NOT_VERIFIED, "the ticket action has not succeeded with a verified ticket"
            )
        plan = plan_from_diff(intent.intent.proposed_diff)
        if plan.system != GITHUB_ISSUES:
            raise CapabilityUnavailableError(TICKET_NOT_VERIFIED, "unsupported ticket system")
        # Same If-Match rule as link_ticket, checked BEFORE the audit record is written so a
        # stale page leaves no orphan record (link_ticket checks it again under its own read).
        _require_if_match(stored.etag, if_match)
        check_editable(incident.status.root)
        # ``owner/name/issues/<n>``, not ``owner/name#<n>``: the key is also the timeline entry's
        # ``ref``, whose grammar has no ``#`` (TicketRef's does).
        ticket_key = f"{plan.repository}/issues/{number}"
        record = await self._audit.append(
            domain_audit_chain_id(scope.customer_id, domain),
            build_after(
                AuditContext.from_scope(
                    scope,
                    correlation_id=correlation_id,
                    operation=OP_TICKET_RECORD,
                    channel="rest",
                    intent_id=intent_id,
                ),
                # The ticket key (ids only) rides as the observed version; never the body.
                make_subject(
                    canonical,
                    INCIDENT_ENTITY_TYPE,
                    target_version=ticket_key,
                    state={"ticket": ticket_key},
                ),
                result="succeeded",
                verified=True,
                detail="ticket_verified",
            ),
        )
        audit_id = getattr(record.audit_id, "root", record.audit_id)
        ref = TicketRef.model_validate(
            {
                "system": GITHUB_ISSUES,
                "ticket_key": ticket_key,
                "url": web_url_for(plan.host, plan.repository, number),
                "created_at": format_ts(self._clock()),
                "intent_id": intent_id,
                "audit_id": str(audit_id),
            }
        )
        return await self._service.link_ticket(
            scope,
            incident_id,
            ref,
            if_match=if_match,
            correlation_id=correlation_id,
            deny=deny,
        )
