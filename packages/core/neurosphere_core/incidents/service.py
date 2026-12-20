"""Incident and alert-rule service for people (PRP-132 item 4).

Authorization is enforced on EVERY call, against the SERVER-DERIVED scope, at execution time
(core ``permits``, so an assignment that expired after the route dependency ran is refused):

* reading an incident needs ``data.read`` on the incident's domain. A list only ever reads the
  domains where the caller holds it; an incident id that is not in one of them (another domain,
  another customer, or no such incident) is the same 404 ``incident_not_found`` and a denial is
  recorded through the injected :data:`DenialSink`;
* acknowledge, assign, comment, resolve and reopen need ``incident.manage`` on the incident's
  domain (Domain Steward only; Admin does NOT hold it, owner decision GD-24). A caller who can
  read the incident but not manage it is 403 ``incident_permission_missing``, recorded;
* the assignee must be a person who CURRENTLY holds ``data.read`` on the incident's domain (asked
  of the policy-store permission recheck, never of the caller's own scope); anyone else is 422
  ``incident_assignee_not_allowed`` and nothing is written;
* rules need customer-level ``config.manage`` (the customer control domain, as PRP-107's
  notification admin), and a rule's domain must be in the caller's cloud and customer.

Every change is ``If-Match`` guarded (missing: 422 ``precondition_required``; stale: 409
``stale_version``), runs through ``run_audited_mutation`` (before and after records on the
incident's domain chain) and appends one timeline entry whose id is derived from the new record
version, so a retry never appends twice. Audit details are ids and reason codes only: a comment
is stored as the timeline entry's ``note`` and never reaches an audit record, log line or error.

Status changes publish ``incident_status_changed`` through PRP-107 (subscriptions on the
incident's domain only). A failed publish is logged; the change stands.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from neurosphere_core.actions.permissions import PermissionRechecker
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_after,
    build_before,
    domain_audit_chain_id,
    run_audited_mutation,
)
from neurosphere_core.audit.builders import Channel, make_subject
from neurosphere_core.auth.scope.permissions import (
    Permission,
    customer_control_domain_id,
    domains_with_permission,
    permits,
    permits_customer_wide,
)
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    NeuroSphereError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.incidents.grouping import build_entry, with_changes
from neurosphere_core.incidents.lifecycle import Move, check_editable, check_transition
from neurosphere_core.incidents.models import (
    ALERT_RULE_ENTITY_TYPE,
    ASSIGNEE_NOT_ALLOWED,
    COMMENT_INVALID,
    DOCUMENT_EXISTS,
    INCIDENT_ENTITY_TYPE,
    INCIDENT_NOT_FOUND,
    INCIDENT_PERMISSION_MISSING,
    MAX_COMMENT_LENGTH,
    MAX_RULES_PER_CUSTOMER,
    OP_ACKNOWLEDGE,
    OP_ASSIGN,
    OP_COMMENT,
    OP_REOPEN,
    OP_RESOLVE,
    OP_RULE_CREATE,
    OP_RULE_DISABLE,
    OP_RULE_UPDATE,
    OP_TICKET_LINK,
    PRECONDITION_REQUIRED,
    RULE_EXISTS,
    RULE_LIMIT,
    RULE_NOT_FOUND,
    AlertRule,
    StoredEntry,
    StoredIncident,
    StoredRule,
    TicketRef,
    format_ts,
    incident_canonical_id,
    invalid,
    rule_canonical_id,
)
from neurosphere_core.incidents.notify import Publisher, status_changed_event
from neurosphere_core.incidents.rules import build_rule
from neurosphere_core.incidents.store import IncidentStores
from neurosphere_core.scope import IdentityScope

__all__ = [
    "RULE_PERMISSION_MISSING",
    "DenialSink",
    "IncidentFilters",
    "IncidentService",
]

RULE_PERMISSION_MISSING: Final = "customer_scope_required"
ASSIGNEE_CHECK_UNAVAILABLE: Final = "incident_assignee_check_unavailable"
MAX_LIST: Final = 200
_PERSON: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]{1,128}:entra:person:p-[0-9a-f]{64}$"
)
_CONTROL: Final = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]")
_LOG: Final = logging.getLogger("neurosphere.incidents.service")


class DenialSink(Protocol):
    """Records a denied attempt (the API passes its authz denial recorder)."""

    def __call__(
        self, permission: str, reason: str, domain_id: str | None, resource_id: str | None
    ) -> Awaitable[None]: ...


async def _no_denials(
    permission: str, reason: str, domain_id: str | None, resource_id: str | None
) -> None:
    return None


PermissionCheck = Callable[[IdentityScope, Permission, str, datetime], bool]
Clock = Callable[[], datetime]


def _default_check(
    scope: IdentityScope, permission: Permission, domain_id: str, now: datetime
) -> bool:
    return permits(scope, permission, now=now, domain_id=domain_id)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _reason(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None) if isinstance(exc, NeuroSphereError) else None
    return reason if isinstance(reason, str) and reason else "error"


def _bare(etag: str) -> str:
    value = etag.strip()
    if value.startswith("W/"):
        value = value[2:]
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _require_if_match(current: str, given: str | None) -> None:
    if given is None or not given.strip():
        raise invalid(PRECONDITION_REQUIRED, "/If-Match", "this change needs If-Match")
    if _bare(current) != _bare(given):
        raise StaleVersionError("the record changed", reason="incident_document_modified")


def _principal(scope: IdentityScope) -> str:
    principal = scope.to_contract().principal.principal_id
    return str(getattr(principal, "root", principal))


@dataclass(frozen=True, slots=True)
class IncidentFilters:
    domain_id: str | None = None
    status: str | None = None
    severity: str | None = None
    source: str | None = None
    entity_id: str | None = None


class IncidentService:
    def __init__(
        self,
        stores: IncidentStores,
        audit: AuditRepository,
        *,
        assignees: PermissionRechecker | None = None,
        publisher: Publisher | None = None,
        permission_check: PermissionCheck = _default_check,
        clock: Clock = _utc_now,
    ) -> None:
        self._stores = stores
        self._audit = audit
        self._assignees = assignees
        self._publisher = publisher
        self._check = permission_check
        self._clock = clock

    @property
    def stores(self) -> IncidentStores:
        return self._stores

    # -- reads -----------------------------------------------------------------------------

    def readable_domains(self, scope: IdentityScope) -> list[str]:
        """Domains where the caller holds ``data.read`` now (sorted)."""
        return sorted(domains_with_permission(scope, Permission.DATA_READ, now=self._clock()))

    async def list_incidents(
        self,
        scope: IdentityScope,
        filters: IncidentFilters,
        *,
        limit: int = 100,
        deny: DenialSink = _no_denials,
    ) -> tuple[list[StoredIncident], list[str]]:
        """Incidents of the readable domains (narrowed by ``filters``), newest first.

        Returns the incidents and the domains read. A ``domain_id`` filter outside the readable
        domains is 403 (recorded), never an empty "allowed" answer for a foreign domain.
        """
        readable = self.readable_domains(scope)
        domains = readable
        if filters.domain_id is not None:
            if filters.domain_id not in readable:
                await deny(
                    Permission.DATA_READ.value, "target_out_of_scope", filters.domain_id, None
                )
                raise ForbiddenError(
                    "this operation needs `data.read`", reason="target_out_of_scope"
                )
            domains = [filters.domain_id]
        limit = max(1, min(limit, MAX_LIST))
        found: list[StoredIncident] = []
        for domain in domains:
            found.extend(
                await self._stores.incidents.list_incidents(
                    scope.customer_id,
                    domain,
                    statuses=(filters.status,) if filters.status else None,
                    severity=filters.severity,
                    entity_id=filters.entity_id,
                    source=filters.source,
                    limit=limit,
                )
            )
        found.sort(key=lambda s: (s.incident.opened_at.root, s.incident.incident_id.root))
        found.reverse()
        return found[:limit], domains

    async def find(
        self,
        scope: IdentityScope,
        incident_id: str,
        *,
        permission: Permission = Permission.DATA_READ,
        deny: DenialSink = _no_denials,
    ) -> StoredIncident:
        """The incident in one of the caller's readable domains, else 404 (recorded)."""
        for domain in self.readable_domains(scope):
            stored = await self._stores.incidents.get(scope.customer_id, domain, incident_id)
            if stored is not None:
                return stored
        await deny(permission.value, INCIDENT_NOT_FOUND, None, None)
        raise NotFoundError("not found", reason=INCIDENT_NOT_FOUND)

    async def timeline(self, stored: StoredIncident) -> list[StoredEntry]:
        incident = stored.incident
        return await self._stores.incidents.timeline(
            incident.customer_id.root, incident.domain_id.root, incident.incident_id.root
        )

    # -- changes ---------------------------------------------------------------------------

    def _ctx(self, scope: IdentityScope, correlation_id: str, operation: str) -> AuditContext:
        channel: Channel = "rest"
        return AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=operation, channel=channel
        )

    async def _manageable(
        self, scope: IdentityScope, incident_id: str, deny: DenialSink
    ) -> StoredIncident:
        stored = await self.find(
            scope, incident_id, permission=Permission.INCIDENT_MANAGE, deny=deny
        )
        domain = stored.incident.domain_id.root
        if not self._check(scope, Permission.INCIDENT_MANAGE, domain, self._clock()):
            await deny(Permission.INCIDENT_MANAGE.value, INCIDENT_PERMISSION_MISSING, domain, None)
            raise ForbiddenError(
                "this operation needs `incident.manage`", reason=INCIDENT_PERMISSION_MISSING
            )
        return stored

    async def _change(
        self,
        scope: IdentityScope,
        stored: StoredIncident,
        operation: str,
        changes: Mapping[str, Any],
        entry: Callable[[Any, datetime], Any],
        *,
        correlation_id: str,
        detail: str,
    ) -> StoredIncident:
        incident = stored.incident
        domain = incident.domain_id.root
        ctx = self._ctx(scope, correlation_id, operation)
        canonical = incident_canonical_id(
            incident.cloud.root, incident.customer_id.root, incident.incident_id.root
        )
        subject = make_subject(
            canonical,
            INCIDENT_ENTITY_TYPE,
            state={"status": incident.status.root, "version": incident.version},
        )
        now = self._clock()
        updated = with_changes(incident, version=incident.version + 1, **changes)

        async def mutate() -> StoredIncident:
            replaced = await self._stores.incidents.replace(stored, updated, if_match=stored.etag)
            await self._stores.incidents.add_entry(entry(updated, now))
            return replaced

        return await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(scope.customer_id, domain),
            before=build_before(ctx, subject),
            mutate=mutate,
            after=lambda _: build_after(
                ctx, subject, result="succeeded", verified=True, detail=detail
            ),
            on_error=lambda exc: build_after(
                ctx, subject, result="failed", verified=False, detail=_reason(exc)
            ),
        )

    async def _publish(self, stored: StoredIncident) -> None:
        if self._publisher is None:
            return
        try:
            await self._publisher.publish(status_changed_event(stored.incident))
        except Exception as exc:
            _LOG.warning(
                "incident status notification not queued",
                extra={"event": "incidents.publish_failed", "error": type(exc).__name__},
            )

    async def move(
        self,
        scope: IdentityScope,
        incident_id: str,
        move: Move,
        *,
        if_match: str | None,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredIncident:
        """Acknowledge, resolve or reopen (409 with a reason code when not allowed)."""
        stored = await self._manageable(scope, incident_id, deny)
        _require_if_match(stored.etag, if_match)
        before = stored.incident.status.root
        after = check_transition(before, move)
        now = format_ts(self._clock())
        changes: dict[str, Any] = {"status": after}
        if move == "acknowledge":
            first = stored.incident.acknowledged_at
            changes["acknowledged_at"] = first.root if first is not None else now
        elif move == "resolve":
            changes["resolved_at"] = now
        operation = {"acknowledge": OP_ACKNOWLEDGE, "resolve": OP_RESOLVE, "reopen": OP_REOPEN}[
            move
        ]
        actor = _principal(scope)

        def entry(updated: Any, at: datetime) -> Any:
            return build_entry(
                updated,
                f"v{updated.version:05d}",
                "status_changed",
                at,
                actor_id=actor,
                status_from=before,
                status_to=after,
            )

        result = await self._change(
            scope,
            stored,
            operation,
            changes,
            entry,
            correlation_id=correlation_id,
            detail=f"{before}:{after}",
        )
        await self._publish(result)
        return result

    async def assign(
        self,
        scope: IdentityScope,
        incident_id: str,
        owner_id: str,
        *,
        if_match: str | None,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredIncident:
        stored = await self._manageable(scope, incident_id, deny)
        _require_if_match(stored.etag, if_match)
        check_editable(stored.incident.status.root)
        domain = stored.incident.domain_id.root
        if not isinstance(owner_id, str) or not _PERSON.fullmatch(owner_id):
            raise invalid(ASSIGNEE_NOT_ALLOWED, "/owner_id", "the assignee is not allowed")
        if not owner_id.startswith(f"{scope.cloud}:{scope.customer_id}:"):
            raise invalid(ASSIGNEE_NOT_ALLOWED, "/owner_id", "the assignee is not allowed")
        if self._assignees is None:
            raise DependencyTransientError(
                "assignee check is not configured", reason=ASSIGNEE_CHECK_UNAVAILABLE
            )
        if not await self._assignees.check(
            owner_id, scope.customer_id, domain, Permission.DATA_READ.value
        ):
            raise invalid(ASSIGNEE_NOT_ALLOWED, "/owner_id", "the assignee is not allowed")
        actor = _principal(scope)

        def entry(updated: Any, at: datetime) -> Any:
            return build_entry(
                updated, f"v{updated.version:05d}", "owner_changed", at, actor_id=actor
            )

        return await self._change(
            scope,
            stored,
            OP_ASSIGN,
            {"owner_id": owner_id},
            entry,
            correlation_id=correlation_id,
            detail="owner_changed",
        )

    async def comment(
        self,
        scope: IdentityScope,
        incident_id: str,
        text: str,
        *,
        if_match: str | None,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredIncident:
        stored = await self._manageable(scope, incident_id, deny)
        _require_if_match(stored.etag, if_match)
        check_editable(stored.incident.status.root)
        note = text.strip() if isinstance(text, str) else ""
        if not note or len(note) > MAX_COMMENT_LENGTH or _CONTROL.search(note):
            raise invalid(COMMENT_INVALID, "/text", "1 to 2000 characters of plain text")
        actor = _principal(scope)

        def entry(updated: Any, at: datetime) -> Any:
            return build_entry(
                updated, f"v{updated.version:05d}", "note", at, actor_id=actor, note=note
            )

        return await self._change(
            scope,
            stored,
            OP_COMMENT,
            {},
            entry,
            correlation_id=correlation_id,
            detail="note_added",
        )

    async def link_ticket(
        self,
        scope: IdentityScope,
        incident_id: str,
        ticket: TicketRef,
        *,
        if_match: str | None,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredIncident:
        """For PRP-133: append a verified ticket reference (at most 8) and a timeline entry."""
        stored = await self._manageable(scope, incident_id, deny)
        _require_if_match(stored.etag, if_match)
        check_editable(stored.incident.status.root)
        refs = [r.model_dump(mode="json") for r in stored.incident.ticket_refs]
        refs.append(ticket.model_dump(mode="json"))
        if len(refs) > 8:
            raise invalid("incident_ticket_limit", "/ticket_refs", "at most 8 tickets")
        actor = _principal(scope)

        def entry(updated: Any, at: datetime) -> Any:
            return build_entry(
                updated,
                f"v{updated.version:05d}",
                "ticket_created",
                at,
                actor_id=actor,
                ref=ticket.ticket_key,
            )

        return await self._change(
            scope,
            stored,
            OP_TICKET_LINK,
            {"ticket_refs": refs},
            entry,
            correlation_id=correlation_id,
            detail="ticket_linked",
        )

    # -- rules -----------------------------------------------------------------------------

    async def _rule_admin(self, scope: IdentityScope, deny: DenialSink) -> None:
        if not permits_customer_wide(scope, Permission.CONFIG_MANAGE, now=self._clock()):
            await deny(Permission.CONFIG_MANAGE.value, RULE_PERMISSION_MISSING, None, None)
            raise ForbiddenError(
                "this operation needs customer-level `config.manage`",
                reason=RULE_PERMISSION_MISSING,
            )

    async def list_rules(
        self, scope: IdentityScope, *, deny: DenialSink = _no_denials
    ) -> list[StoredRule]:
        await self._rule_admin(scope, deny)
        return await self._stores.rules.list_rules(scope.customer_id)

    async def get_rule(
        self, scope: IdentityScope, alert_rule_id: str, *, deny: DenialSink = _no_denials
    ) -> StoredRule:
        await self._rule_admin(scope, deny)
        domain = await self._stores.rules.find_claim(scope.customer_id, alert_rule_id)
        stored = (
            None
            if domain is None
            else await self._stores.rules.get(scope.customer_id, domain, alert_rule_id)
        )
        if stored is None:
            raise NotFoundError("not found", reason=RULE_NOT_FOUND)
        return stored

    async def _rule_mutation(
        self,
        scope: IdentityScope,
        rule: AlertRule,
        operation: str,
        correlation_id: str,
        mutate: Callable[[], Awaitable[StoredRule]],
    ) -> StoredRule:
        ctx = self._ctx(scope, correlation_id, operation)
        subject = make_subject(
            rule_canonical_id(rule.cloud.root, rule.customer_id.root, rule.alert_rule_id.root),
            ALERT_RULE_ENTITY_TYPE,
            state={"version": rule.version, "enabled": rule.enabled, "source": rule.source},
        )
        return await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(scope.customer_id, rule.domain_id.root),
            before=build_before(ctx, subject),
            mutate=mutate,
            after=lambda _: build_after(
                ctx, subject, result="succeeded", verified=True, detail=operation
            ),
            on_error=lambda exc: build_after(
                ctx, subject, result="failed", verified=False, detail=_reason(exc)
            ),
        )

    async def create_rule(
        self,
        scope: IdentityScope,
        alert_rule_id: str,
        body: Mapping[str, Any],
        *,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredRule:
        await self._rule_admin(scope, deny)
        rule = build_rule(
            body,
            alert_rule_id=alert_rule_id,
            version=1,
            cloud=str(scope.cloud),
            customer_id=scope.customer_id,
        )
        if await self._stores.rules.count_claims(scope.customer_id) >= MAX_RULES_PER_CUSTOMER:
            raise invalid(RULE_LIMIT, "/alert_rule_id", "at most 200 rules per customer")
        control = customer_control_domain_id(str(scope.cloud), scope.customer_id)

        async def mutate() -> StoredRule:
            try:
                await self._stores.rules.claim(
                    scope.customer_id, control, alert_rule_id, rule.domain_id.root
                )
            except StaleVersionError as exc:
                if exc.reason == DOCUMENT_EXISTS:
                    raise StaleVersionError(
                        "an alert rule with this id exists", reason=RULE_EXISTS
                    ) from None
                raise
            return await self._stores.rules.create(rule)

        return await self._rule_mutation(scope, rule, OP_RULE_CREATE, correlation_id, mutate)

    async def update_rule(
        self,
        scope: IdentityScope,
        alert_rule_id: str,
        body: Mapping[str, Any],
        *,
        if_match: str | None,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredRule:
        """Replace the rule's fields (its domain cannot move: a new rule is a new id)."""
        current = await self.get_rule(scope, alert_rule_id, deny=deny)
        _require_if_match(current.etag, if_match)
        rule = build_rule(
            body,
            alert_rule_id=alert_rule_id,
            version=current.rule.version + 1,
            cloud=str(scope.cloud),
            customer_id=scope.customer_id,
        )
        if rule.domain_id != current.rule.domain_id:
            raise invalid("alert_rule_domain_fixed", "/domain_id", "a rule cannot change domain")
        return await self._rule_mutation(
            scope,
            rule,
            OP_RULE_UPDATE,
            correlation_id,
            lambda: self._stores.rules.replace(rule, if_match=current.etag),
        )

    async def disable_rule(
        self,
        scope: IdentityScope,
        alert_rule_id: str,
        *,
        if_match: str | None,
        correlation_id: str,
        deny: DenialSink = _no_denials,
    ) -> StoredRule:
        """Rules are disabled, never deleted (their incidents keep naming them)."""
        current = await self.get_rule(scope, alert_rule_id, deny=deny)
        _require_if_match(current.etag, if_match)
        body = current.rule.model_dump(mode="json")
        body.update(version=current.rule.version + 1, enabled=False)
        rule = AlertRule.model_validate(body)
        return await self._rule_mutation(
            scope,
            rule,
            OP_RULE_DISABLE,
            correlation_id,
            lambda: self._stores.rules.replace(rule, if_match=current.etag),
        )
