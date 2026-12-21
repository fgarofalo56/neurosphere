"""The attestation tick (PRP-130 item 4): materialize, remind, mark overdue, escalate, waive, stamp.

One :class:`AttestationEngine` pass walks the domains of the worker's OWN derived scope (never
widened) and, per domain:

1. ACTIVE campaigns: one obligation per selected subject for the current cycle, created
   idempotently (deterministic id, one create-only write per obligation: a failed write leaves
   nothing behind, so a rerun or a second worker creates it exactly once).
2. Open obligations (``pending``, ``overdue``): reminders (one ``attestation_due`` per
   obligation, cycle and offset), ``pending -> overdue`` with one ``attestation_overdue``, and
   after the escalation days ONE HITL review (kind ``recommendation``, action kind
   ``attestation_overdue_review``) per obligation.
3. Review read-back: an approved review of EXACTLY this obligation waives it; a rejected one
   leaves it overdue; an approval by an accountable person of the subject is refused.
4. Heals over recently attested obligations (any campaign status): the owner stamp for an
   ``owner_recertification`` ``still_owned`` statement, and the review and notice for a
   ``retire_requested`` statement. Neither changes any lifecycle.

Notifications are published BEFORE the obligation write that records them: the publisher
de-duplicates on a key naming obligation, cycle and offset, so a crash or a lost ETag race
republishes harmlessly and never loses a notice. Every write needs the ETag; a race loser skips.
Every obligation is isolated: one failure is counted and logged by reason code and never stops
the tick. Audit details are ids and reason codes only; logs carry counts and reason codes.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Protocol

from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.risk.v1.attestation import Attestation
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_after,
    build_before,
    domain_audit_chain_id,
    run_audited_mutation,
)
from neurosphere_core.audit.builders import make_subject
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.catalog.attestation import (
    AttestationStores,
    Obligation,
    ObligationMeta,
    StoredCampaign,
    StoredObligation,
    attestation_canonical_id,
    current_cycle,
    plan_campaign,
    plan_reminders,
    review_item_id_for,
)
from neurosphere_core.catalog.attestation.directory import SubjectDirectory
from neurosphere_core.catalog.attestation.models import (
    ATTESTATION_ENTITY_TYPE,
    OPERATION_ESCALATE,
    OPERATION_OVERDUE,
    OPERATION_RETIRE_REVIEW,
    OPERATION_WAIVE,
    OVERDUE_REVIEW_ACTION_KIND,
    RETIRE_REVIEW_ACTION_KIND,
    format_ts,
    parse_ts,
)
from neurosphere_core.catalog.attestation.notify import (
    Publisher,
    due_event,
    overdue_event,
    retire_requested_event,
)
from neurosphere_core.errors import NeuroSphereError, StaleVersionError
from neurosphere_core.hitl import HitlService, ImmutableDecision, ReviewItem
from neurosphere_core.scope import IdentityScope

__all__ = [
    "ATTESTATION_ACTOR",
    "AttestationEngine",
    "OwnerStamper",
    "TickReport",
]

ATTESTATION_ACTOR: Final = Actor(
    principal_pseudonym="svc.neurosphere-attestation",
    principal_kind="service_principal",
    on_behalf_of=None,
)
_SCOPE_HASH: Final = sha256_digest({"system_scope": "neurosphere.attestation"})
#: How long after an attestation the stamp and the retire review are retried.
HEAL_LOOKBACK: Final = timedelta(days=30)
_PAGE: Final = 100
_HEAL_ROWS: Final = 200
_LOG: Final = logging.getLogger("neurosphere.workers.attestation")


class ScopeSource(Protocol):
    async def get(self) -> IdentityScope: ...


class OwnerStamper(Protocol):
    async def stamp(
        self, scope: IdentityScope, obligation: Obligation, valid_for_days: int, now: datetime
    ) -> str:
        """``stamped``, ``current`` (already at least as new) or ``skipped`` (owner not active)."""
        ...


@dataclass
class TickReport:
    materialized: int = 0
    reminders: int = 0
    overdue: int = 0
    escalated: int = 0
    waived: int = 0
    stamped: int = 0
    retire_reviews: int = 0
    lost_races: int = 0
    failures: int = 0
    truncated_reason: str | None = None
    skipped: dict[str, int] = field(default_factory=dict)

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1


class _Budget:
    def __init__(self, subjects: int, seconds: float, clock: Callable[[], float]) -> None:
        self._left = subjects
        self._deadline = clock() + seconds
        self._clock = clock
        self.reason: str | None = None

    def take(self, count: int = 1) -> bool:
        if self.reason is not None:
            return False
        if self._clock() >= self._deadline:
            self.reason = "time_budget"
            return False
        if self._left < count:
            self.reason = "subject_budget"
            return False
        self._left -= count
        return True


def _own_review(item: ReviewItem, obligation: Obligation, purpose: str, action_kind: str) -> bool:
    """True only for THIS obligation's own review: nothing else may ever act on it."""
    record = obligation.attestation
    customer, domain = record.customer_id.root, obligation.domain_id
    return (
        item.item_id == review_item_id_for(purpose, customer, domain, obligation.attestation_id)
        and item.kind == "recommendation"
        and item.action_kind == action_kind
        and item.customer_id == customer
        and item.domain_id == domain
        and item.subject_ref
        == attestation_canonical_id(record.cloud.root, customer, obligation.attestation_id)
    )


def _reviewer_person(item: ReviewItem, decision: ImmutableDecision) -> str | None:
    reviewer = decision.reviewer
    kind = "person" if reviewer.principal_kind == "user" else "principal"
    return ":".join((item.cloud, item.customer_id, "entra", kind, reviewer.principal_pseudonym))


def _with_meta(obligation: Obligation, **changes: Any) -> Obligation:
    meta = ObligationMeta.model_validate({**obligation.meta.model_dump(), **changes})
    return Obligation(attestation=obligation.attestation, meta=meta)


class AttestationEngine:
    def __init__(
        self,
        stores: AttestationStores,
        directory: SubjectDirectory,
        scopes: ScopeSource,
        audit: AuditRepository,
        *,
        customer_id: str,
        stamper: OwnerStamper | None = None,
        hitl: HitlService | None = None,
        publisher: Publisher | None = None,
        subject_budget: int = 2000,
        time_budget_seconds: float = 120.0,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._stores = stores
        self._directory = directory
        self._scopes = scopes
        self._audit = audit
        self._customer = customer_id
        self._stamper = stamper
        self._hitl = hitl
        self._publisher = publisher
        self._subjects = subject_budget
        self._seconds = time_budget_seconds
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic = monotonic
        self._correlation = "corr-" + uuid.uuid4().hex

    # -- the tick --------------------------------------------------------------------------

    async def tick(self) -> TickReport:
        report = TickReport()
        scope = await self._scopes.get()
        if scope.customer_id != self._customer:
            report.skip("worker_scope_customer_mismatch")
            return report
        self._correlation = "corr-" + uuid.uuid4().hex
        budget = _Budget(self._subjects, self._seconds, self._monotonic)
        now = self._clock()
        for domain in sorted(scope.allowed_domains):
            if budget.reason is not None:
                break
            await self._domain(scope, domain, now, budget, report)
        report.truncated_reason = budget.reason
        return report

    async def _domain(
        self, scope: IdentityScope, domain: str, now: datetime, budget: _Budget, report: TickReport
    ) -> None:
        try:
            campaigns = await self._stores.campaigns.list(
                self._customer, domain, status="active", limit=200
            )
        except Exception as exc:
            report.failures += 1
            _LOG.warning("campaign list failed", extra={"reason": type(exc).__name__})
            return
        for stored in campaigns:
            if budget.reason is not None:
                return
            await self._materialize(scope, stored, now, budget, report)
            await self._process_open(stored, now, budget, report)
        await self._heal(scope, domain, now, budget, report)

    # -- 1. materialize --------------------------------------------------------------------

    async def _materialize(
        self,
        scope: IdentityScope,
        stored: StoredCampaign,
        now: datetime,
        budget: _Budget,
        report: TickReport,
    ) -> None:
        campaign = stored.campaign
        try:
            found = await self._directory.facts(
                scope,
                campaign.domain_id,
                campaign.attestation_kind,
                now,
                max_subjects=min(self._subjects, 2000),
                max_seconds=self._seconds,
            )
        except Exception as exc:
            report.failures += 1
            _LOG.warning("subject read failed", extra={"reason": type(exc).__name__})
            return
        if found.truncated:
            report.skip(found.reason or "source_truncated")
        for planned in plan_campaign(campaign, found.facts, cycle=current_cycle(campaign, now)):
            if not budget.take():
                return
            try:
                _stored, created = await self._stores.attestations.create_if_absent(planned)
            except Exception as exc:
                report.failures += 1
                _LOG.warning("obligation create failed", extra={"reason": type(exc).__name__})
                continue
            report.materialized += int(created)

    # -- 2. open obligations ---------------------------------------------------------------

    async def _process_open(
        self, stored: StoredCampaign, now: datetime, budget: _Budget, report: TickReport
    ) -> None:
        campaign = stored.campaign
        for status in ("pending", "overdue"):
            after: str | None = None
            while budget.reason is None:
                page = await self._stores.attestations.list(
                    self._customer,
                    campaign.domain_id,
                    campaign_id=campaign.campaign_id,
                    status=status,
                    limit=_PAGE,
                    after_id=after,
                )
                for item in page:
                    if not budget.take():
                        return
                    await self._guard(report, self._open_one, stored, item, now, report)
                if len(page) < _PAGE:
                    break
                after = page[-1].obligation.attestation_id

    async def _guard(
        self, report: TickReport, step: Callable[..., Awaitable[None]], *args: Any
    ) -> None:
        try:
            await step(*args)
        except StaleVersionError:
            report.lost_races += 1
        except NeuroSphereError as exc:
            report.failures += 1
            _LOG.warning("attestation step failed", extra={"reason": getattr(exc, "reason", "")})
        except Exception as exc:
            report.failures += 1
            _LOG.warning("attestation step failed", extra={"reason": type(exc).__name__})

    async def _open_one(
        self, campaign: StoredCampaign, item: StoredObligation, now: datetime, report: TickReport
    ) -> None:
        current = item
        plan = plan_reminders(current.obligation, campaign.campaign, now)
        if plan.become_overdue:
            current = await self._mark_overdue(current, now, report)
            plan = plan_reminders(current.obligation, campaign.campaign, now)
        if plan.offsets:
            await self._remind(current, plan.offsets, report)
            return
        if current.obligation.status != "overdue":
            return
        if plan.escalate:
            current = await self._escalate(current, now, report)
        if current.obligation.meta.review_item_id is not None:
            await self._sync_review(current, now, report)

    async def _publish(self, event: Any) -> None:
        if self._publisher is not None:
            await self._publisher.publish(event)

    async def _remind(
        self, item: StoredObligation, offsets: tuple[int, ...], report: TickReport
    ) -> None:
        for offset in offsets:
            await self._publish(due_event(item.obligation, offset))
        sent = tuple(sorted({*item.obligation.meta.reminders_sent, *offsets}, reverse=True))
        await self._stores.attestations.replace(
            _with_meta(item.obligation, reminders_sent=sent), if_match=item.etag
        )
        report.reminders += len(offsets)

    async def _mark_overdue(
        self, item: StoredObligation, now: datetime, report: TickReport
    ) -> StoredObligation:
        await self._publish(overdue_event(item.obligation))
        moved = Obligation(
            attestation=Attestation.model_validate(
                {**item.obligation.attestation.model_dump(mode="json"), "status": "overdue"}
            ),
            meta=ObligationMeta.model_validate(
                {**item.obligation.meta.model_dump(), "overdue_at": format_ts(now)}
            ),
        )
        stored = await self._audited(
            moved,
            OPERATION_OVERDUE,
            "marked_overdue",
            lambda: self._stores.attestations.replace(moved, if_match=item.etag),
        )
        report.overdue += 1
        return stored

    async def _escalate(
        self, item: StoredObligation, now: datetime, report: TickReport
    ) -> StoredObligation:
        if self._hitl is None:
            report.skip("hitl_unconfigured")
            return item
        obligation = item.obligation
        item_id = review_item_id_for(
            OVERDUE_REVIEW_ACTION_KIND,
            self._customer,
            obligation.domain_id,
            obligation.attestation_id,
        )
        review = await self._open_review(
            obligation, item_id, OVERDUE_REVIEW_ACTION_KIND, OVERDUE_REVIEW_ACTION_KIND, now
        )
        if review is None:
            report.skip("review_item_foreign")
            return item
        moved = _with_meta(obligation, review_item_id=item_id, review_state="open")
        stored = await self._audited(
            moved,
            OPERATION_ESCALATE,
            "review_opened",
            lambda: self._stores.attestations.replace(moved, if_match=item.etag),
        )
        report.escalated += 1
        return stored

    async def _open_review(
        self, obligation: Obligation, item_id: str, purpose: str, action_kind: str, now: datetime
    ) -> ReviewItem | None:
        """Open this obligation's review, or adopt it after a lost write (own items only)."""
        assert self._hitl is not None
        record = obligation.attestation
        owners = obligation.meta.owner_person_ids
        try:
            return await self._hitl.open_item(
                kind="recommendation",
                action_kind=action_kind,
                customer_id=self._customer,
                domain_id=obligation.domain_id,
                subject_ref=attestation_canonical_id(
                    record.cloud.root, self._customer, obligation.attestation_id
                ),
                now=now,
                correlation_id=self._correlation,
                item_id=item_id,
                maker_principal_id=owners[0] if owners else None,
                maker_on_behalf_of_principal_id=owners[1] if len(owners) > 1 else None,
            )
        except StaleVersionError as exc:
            if exc.reason != "review_item_exists":
                raise
        existing = await self._hitl.get(item_id)
        if existing is None or not _own_review(existing, obligation, purpose, action_kind):
            return None
        return existing

    # -- 3. review read-back ---------------------------------------------------------------

    async def _sync_review(self, item: StoredObligation, now: datetime, report: TickReport) -> None:
        obligation = item.obligation
        if self._hitl is None or obligation.status != "overdue":
            return
        review = await self._hitl.get(obligation.meta.review_item_id or "")
        if review is None:
            return
        if (
            not _own_review(
                review, obligation, OVERDUE_REVIEW_ACTION_KIND, OVERDUE_REVIEW_ACTION_KIND
            )
            or review.item_id != obligation.meta.review_item_id
        ):
            report.skip("review_item_foreign")
            _LOG.warning("foreign review item ignored", extra={"reason": "review_item_foreign"})
            return
        state = review.state_name
        if state == "approved":
            await self._apply_decision(item, review, now, report)
        elif state in ("rejected", "expired") and obligation.meta.review_state != state:
            moved = _with_meta(obligation, review_state=state)
            await self._stores.attestations.replace(moved, if_match=item.etag)

    async def _apply_decision(
        self, item: StoredObligation, review: ReviewItem, now: datetime, report: TickReport
    ) -> None:
        assert self._hitl is not None
        obligation = item.obligation
        decision = None
        for candidate in await self._hitl.decisions(review.item_id):
            if (
                str(candidate.decision_id.root) == review.decision_id
                and str(candidate.review_item_id.root) == review.item_id
            ):
                decision = candidate
        if decision is None or decision.decision != "approved":
            return
        reviewer = _reviewer_person(review, decision)
        if reviewer is None or reviewer in obligation.meta.owner_person_ids:
            # The accountable person cannot waive their own non-response.
            report.skip("self_review_refused")
            if obligation.meta.review_state != "refused":
                moved = _with_meta(obligation, review_state="refused")
                await self._stores.attestations.replace(moved, if_match=item.etag)
            return
        waived = Obligation(
            attestation=Attestation.model_validate(
                {**obligation.attestation.model_dump(mode="json"), "status": "waived"}
            ),
            meta=ObligationMeta.model_validate(
                {
                    **obligation.meta.model_dump(),
                    "review_state": "approved",
                    "waived_at": format_ts(review.decided_at or now),
                    "waived_reviewer": decision.reviewer.principal_pseudonym,
                }
            ),
        )
        await self._audited(
            waived,
            OPERATION_WAIVE,
            "waived",
            lambda: self._stores.attestations.replace(waived, if_match=item.etag),
        )
        report.waived += 1

    # -- 4. heals --------------------------------------------------------------------------

    async def _heal(
        self, scope: IdentityScope, domain: str, now: datetime, budget: _Budget, report: TickReport
    ) -> None:
        try:
            recent = await self._stores.attestations.list(
                self._customer, domain, status="attested", newest_attested=True, limit=_HEAL_ROWS
            )
        except Exception as exc:
            report.failures += 1
            _LOG.warning("heal list failed", extra={"reason": type(exc).__name__})
            return
        for item in recent:
            record = item.obligation.attestation
            if (
                record.attested_at is None
                or now - parse_ts(record.attested_at.root) > HEAL_LOOKBACK
            ):
                break
            if not budget.take():
                return
            statement = record.statement_code
            if statement == "retire_requested":
                await self._guard(report, self._retire_review, item.obligation, now, report)
            elif statement == "still_owned" and record.attestation_kind == "owner_recertification":
                await self._guard(report, self._stamp, scope, item.obligation, now, report)

    async def _stamp(
        self, scope: IdentityScope, obligation: Obligation, now: datetime, report: TickReport
    ) -> None:
        if self._stamper is None:
            report.skip("stamper_unconfigured")
            return
        campaign_id = obligation.attestation.campaign_id
        campaign = (
            None
            if campaign_id is None
            else await self._stores.campaigns.get(self._customer, obligation.domain_id, campaign_id)
        )
        valid_for = 365 if campaign is None else campaign.campaign.valid_for_days
        outcome = await self._stamper.stamp(scope, obligation, valid_for, now)
        if outcome == "stamped":
            report.stamped += 1
            await self._audit_note(obligation, "attestation.owner_stamp", "owner_stamped", now)
        elif outcome == "skipped":
            report.skip("owner_not_active")

    async def _retire_review(
        self, obligation: Obligation, now: datetime, report: TickReport
    ) -> None:
        if self._hitl is None:
            report.skip("hitl_unconfigured")
            return
        item_id = review_item_id_for(
            RETIRE_REVIEW_ACTION_KIND,
            self._customer,
            obligation.domain_id,
            obligation.attestation_id,
        )
        # One review per request; an item that exists but is not this obligation's own is left.
        existing = await self._hitl.get(item_id)
        if existing is not None:
            if not _own_review(
                existing, obligation, RETIRE_REVIEW_ACTION_KIND, RETIRE_REVIEW_ACTION_KIND
            ):
                report.skip("review_item_foreign")
            return
        # Notice first (de-duplicated by key), then the review: a crash between them re-sends the
        # same key and never loses the notice.
        await self._publish(retire_requested_event(obligation))
        review = await self._open_review(
            obligation, item_id, RETIRE_REVIEW_ACTION_KIND, RETIRE_REVIEW_ACTION_KIND, now
        )
        if review is None:
            report.skip("review_item_foreign")
            return
        await self._audit_note(obligation, OPERATION_RETIRE_REVIEW, "retire_review_opened", now)
        report.retire_reviews += 1

    # -- audit -----------------------------------------------------------------------------

    def _context(self, operation: str) -> AuditContext:
        return AuditContext.model_validate(
            {
                "actor": ATTESTATION_ACTOR.model_dump(mode="json"),
                "scope_hash": _SCOPE_HASH,
                "correlation_id": self._correlation,
                "operation": operation,
                "channel": "worker",
                "intent_id": None,
            }
        )

    async def _audited(
        self,
        obligation: Obligation,
        operation: str,
        detail: str,
        mutate: Callable[[], Awaitable[StoredObligation]],
    ) -> StoredObligation:
        record = obligation.attestation
        ctx = self._context(operation)
        subject = make_subject(
            attestation_canonical_id(record.cloud.root, self._customer, obligation.attestation_id),
            ATTESTATION_ENTITY_TYPE,
            state={"status": record.status, "cycle": obligation.meta.cycle},
        )
        return await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(self._customer, obligation.domain_id),
            before=build_before(ctx, subject),
            mutate=mutate,
            after=lambda _: build_after(
                ctx, subject, result="succeeded", verified=True, detail=detail
            ),
            on_error=lambda exc: build_after(
                ctx,
                subject,
                result="failed",
                verified=False,
                detail=str(getattr(exc, "reason", "error")),
            ),
        )

    async def _audit_note(
        self, obligation: Obligation, operation: str, detail: str, now: datetime
    ) -> None:
        async def done() -> StoredObligation:
            current = await self._stores.attestations.get(
                self._customer, obligation.domain_id, obligation.attestation_id
            )
            assert current is not None
            return current

        await self._audited(obligation, operation, detail, done)
