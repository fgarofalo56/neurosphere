"""Assemble the ten-step governance trail of one violation (PRP-109 item 2).

The assembler FOLLOWS IDS from the violation; it never searches by free text and never reads
interaction content. Each step is derived from the store that owns the fact, and a component that
is not installed makes the steps that depend on it ``missing`` (status only):

==================== ==========================================================================
step                 source
==================== ==========================================================================
``registered``       the subject agent version (catalog, in the caller's scope) or, when the
                     catalog hides it from an auditor, the approval submission that names it.
                     A content-rule violation's subject is the AGENT (captures carry the
                     agent, not the version); the version is then the target of the fix intent
                     naming the violation, else the single version of that agent (per the
                     catalog) targeted by an ``agent_version_approve`` intent of the domain
                     (none or several: missing, never a guess)
``approved``         the ``agent_version_approve`` intent targeting that version (intent store);
                     ``succeeded`` with a matching read-back, else ``failed`` when it ended badly
``captured``         interaction METADATA (``get_metadata``) of the violation's evidence ids
``classified``       the same records' ``findings_summary`` / ``redaction_state``
``violation_opened`` the violation itself (and its ``govpolicy.violation_open`` audit record)
``notified``         outbox deliveries whose subject is the violation and whose event class is
                     ``policy_violation_opened``; one ``delivered`` is enough, all dead is failed
``fix_proposed``     the ``agent_version_suspend`` intent whose evidence names the violation
``fix_approved``     the approved HITL decision of that intent's review item
``fix_verified``     that intent ``succeeded`` with ``execution.verify_matched`` (the executor
                     read the target back); a mismatch or a failed intent is ``failed``
``violation_resolved`` the violation's ``resolved`` status and resolution
==================== ==========================================================================

Audit gathering (bounded, never by target id, which the audit search cannot filter on): the
objects above carry the correlation ids their audit records were written under (the violation's,
each interaction's, each intent's and each HITL decision's), so the assembler asks the existing
audit SEARCH store for those correlation ids on the two chains that can hold them (the domain
chain and the customer's governance-policy chain) and keeps only records whose operation and
subject match the step. The violation-resolve record has no stored correlation id; it is found
by operation on the governance-policy chain and matched on its subject.

Chain verification: gathered records are grouped per chain; when the span from the lowest to the
highest sequence fits one audit read range the whole run (plus its predecessor as anchor) is read
and verified with ``verify_chain``; otherwise each contiguous segment is verified against an anchor
read. A search or read failure never raises: it leaves ``chain_verified`` false.

Bounds: 200 audit records, 20 interactions, 10 pages of 100 intents, 500 deliveries; any cut sets
``truncated``.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from neurosphere_contracts.audit.v1.audit_record import AuditRecord
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_contracts.notifications.v1.notification import NotificationDelivery
from neurosphere_core.actions.models import StoredIntent
from neurosphere_core.actions.store import IntentStore
from neurosphere_core.audit import AuditRepository, verify_chain
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.audit.repository import MAX_RANGE
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.governance.policy import (
    StoredViolation,
    governance_policy_chain_id,
    violation_canonical_id,
)
from neurosphere_core.hitl import HitlService
from neurosphere_core.hitl.decisions import ImmutableDecision
from neurosphere_core.interactions.store import InteractionStore
from neurosphere_core.notifications.outbox import OutboxStore
from neurosphere_core.observability import get_logger
from neurosphere_core.scope import IdentityScope

from neurosphere_api.audit.search_store import AuditSearchFilter, AuditSearchStore
from neurosphere_api.governance.trail.models import (
    GovernanceTrail,
    StepName,
    StepStatus,
    TrailStep,
)

__all__ = [
    "MAX_AUDIT_RECORDS",
    "MAX_INTERACTIONS",
    "TrailAssembler",
    "TrailSources",
]

MAX_AUDIT_RECORDS: Final = 200
MAX_INTERACTIONS: Final = 20
_INTENT_PAGE: Final = 100
_INTENT_PAGES: Final = 10
_DELIVERY_SCAN: Final = 500
_PROBE_LIMIT: Final = 100
_MAX_SEGMENTS: Final = 50
_SEARCH_SINCE: Final = datetime(2000, 1, 1, tzinfo=UTC)
_SEARCH_UNTIL: Final = datetime(2100, 1, 1, tzinfo=UTC)

_OP_APPROVE_SUBMIT: Final = "catalog.approval.submit"
_OP_CAPTURE: Final = "interaction.capture"
_OP_VIOLATION_OPEN: Final = "govpolicy.violation_open"
_OP_VIOLATION_RESOLVE: Final = "govpolicy.violation_resolve"
_OP_DRAFT: Final = "action.draft"
_OPS_APPROVAL: Final = ("action.approve", "hitl.decide.maker_checker")
_OP_EXECUTE: Final = "action.execute"
_KIND_APPROVE: Final = "agent_version_approve"
_KIND_SUSPEND: Final = "agent_version_suspend"
_EVENT_OPENED: Final = "policy_violation_opened"
_BAD_INTENT_STATES: Final = frozenset({"failed", "rolled_back", "expired"})
_MAX_VISIBLE_REFS: Final = 64
_AGENT_TYPE: Final = "agent"
_VERSION_TYPE: Final = "agent_version"
#: Catalog reads when mapping an agent subject to a version through its approve intents.
_MAX_VERSION_LOOKUPS: Final = 20

_LOG = get_logger("neurosphere_api.governance.trail")


@dataclass(frozen=True, slots=True)
class TrailSources:
    """The components the trail reads; ``None`` means the component is not installed."""

    scope: IdentityScope
    audit: AuditRepository | None = None
    search: AuditSearchStore | None = None
    intents: IntentStore | None = None
    hitl: HitlService | None = None
    outbox: OutboxStore | None = None
    interactions: InteractionStore | None = None
    catalog: CatalogRepository | None = None


def _ts(value: object) -> str | None:
    """Timestamp text of a contract timestamp (``RootModel[str]``), a ``datetime`` or a string."""
    if value is None:
        return None
    root = getattr(value, "root", value)
    if isinstance(root, datetime):
        return root.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return root if isinstance(root, str) else None


def _tail_id(ref: str) -> str:
    return ref.rsplit(":", 1)[-1]


def _pick(candidates: Sequence[StoredIntent]) -> StoredIntent | None:
    """A succeeded intent if any, else the newest."""
    if not candidates:
        return None
    ordered = sorted(candidates, key=lambda s: s.intent.created_at.root, reverse=True)
    for stored in ordered:
        if stored.state == "succeeded":
            return stored
    return ordered[0]


@dataclass(slots=True)
class _Gathered:
    """Mutable working set of one assembly."""

    records: dict[str, AuditRecord]
    truncated: bool = False
    degraded: bool = False


class TrailAssembler:
    def __init__(self, sources: TrailSources) -> None:
        self._src = sources

    # -- entry point -------------------------------------------------------------------------

    async def assemble(self, stored: StoredViolation) -> GovernanceTrail:
        violation = stored.violation
        customer = violation.customer_id.root
        domain = violation.domain_id.root
        canonical = violation_canonical_id(
            violation.cloud.root, customer, violation.violation_id.root
        )
        gathered = _Gathered(records={})

        interactions, cut = await self._interactions(stored)
        gathered.truncated |= cut
        approvals, fixes, cut = await self._intents(customer, domain, canonical)
        gathered.truncated |= cut
        suspend = _pick(fixes)
        version_id = self._agent_version_id(stored, interactions)
        if version_id is None:
            version_id = await self._version_of_agent(stored, suspend, approvals)
        approve = _pick(
            [a for a in approvals if version_id is not None and _target(a) == version_id]
        )
        approve_decisions = await self._decisions(approve)
        suspend_decisions = await self._decisions(suspend)
        deliveries, cut = await self._deliveries(customer, canonical)
        gathered.truncated |= cut
        entity_time = await self._entity_time(version_id)

        await self._gather_audit(
            gathered,
            stored,
            canonical,
            interactions,
            [(approve, approve_decisions), (suspend, suspend_decisions)],
        )
        records = list(gathered.records.values())
        verified = await self._verify(records, gathered)

        steps = [
            self._registered(version_id, entity_time, records),
            self._approved(approve, approve_decisions, records),
            self._captured(interactions, records),
            self._classified(interactions, records),
            self._opened(stored, canonical, records),
            self._notified(deliveries, records),
            self._fix_proposed(suspend, records),
            self._fix_approved(suspend, suspend_decisions, records),
            self._fix_verified(suspend, records),
            self._resolved(stored, canonical, records),
        ]
        return GovernanceTrail(
            violation_id=violation.violation_id.root,
            domain_id=domain,
            steps=steps,
            complete=all(s.status == "present" for s in steps),
            chain_verified=verified and not gathered.degraded,
            truncated=gathered.truncated,
        )

    # -- sources -----------------------------------------------------------------------------

    async def _interactions(self, stored: StoredViolation) -> tuple[list[InteractionRecord], bool]:
        """Metadata of the evidence interactions (``get_metadata`` only; no content read)."""
        store = self._src.interactions
        if store is None:
            return [], False
        violation = stored.violation
        ids = list(
            dict.fromkeys(
                _tail_id(e.ref)
                for e in violation.evidence
                if e.evidence_kind == "interaction_record"
            )
        )
        cut = len(ids) > MAX_INTERACTIONS
        found: list[InteractionRecord] = []
        for interaction_id in ids[:MAX_INTERACTIONS]:
            try:
                record = await store.get_metadata(
                    violation.customer_id.root, violation.domain_id.root, interaction_id
                )
            except Exception as exc:
                _LOG.warning(
                    "trail interaction read failed", extra={"error_type": type(exc).__name__}
                )
                continue
            if (
                record is not None
                and record.cloud.root == violation.cloud.root
                and record.customer_id.root == violation.customer_id.root
                and record.domain_id.root == violation.domain_id.root
            ):
                found.append(record)
        return found, cut

    @staticmethod
    def _agent_version_id(
        stored: StoredViolation, interactions: Sequence[InteractionRecord]
    ) -> str | None:
        """The version named by the violation itself, or carried on an evidence interaction of
        the violation's agent (captures from the ingest edge carry only the agent)."""
        subject = stored.violation.subject
        if subject.entity_type == _VERSION_TYPE:
            return subject.canonical_id
        agent = subject.canonical_id if subject.entity_type == _AGENT_TYPE else None
        for record in interactions:
            version = _text(record.agent_version_id)
            if version is None:
                continue
            if agent is not None and _text(record.agent_id) != agent:
                continue
            return version
        return None

    async def _version_of_agent(
        self,
        stored: StoredViolation,
        suspend: StoredIntent | None,
        approvals: Sequence[StoredIntent],
    ) -> str | None:
        """Map a violation whose subject is an AGENT to one of its versions, never by guessing.

        1. The fix: the ``agent_version_suspend`` intent whose evidence names this violation
           targets the version a steward chose to suspend for it (an explicit link). It is
           refused only when the catalog shows that version belongs to another agent or domain.
        2. Otherwise the ``agent_version_approve`` intents of the violation's domain: their
           distinct target versions (at most :data:`_MAX_VERSION_LOOKUPS` catalog reads) whose
           catalog entity is a version of this agent in this domain. Exactly one is the answer;
           none or several (ambiguous) is ``None``, so ``registered``/``approved`` stay missing.

        A catalog failure never raises: the candidate is treated as unconfirmed.
        """
        violation = stored.violation
        subject = violation.subject
        if subject.entity_type != _AGENT_TYPE:
            return None
        agent = subject.canonical_id
        domain = violation.domain_id.root
        if suspend is not None and _type_of(_target(suspend)) == _VERSION_TYPE:
            owner = await self._version_owner(_target(suspend))
            if owner is None or owner == (agent, domain):
                return _target(suspend)
        candidates = list(
            dict.fromkeys(_target(a) for a in approvals if _type_of(_target(a)) == _VERSION_TYPE)
        )[:_MAX_VERSION_LOOKUPS]
        matched = [
            version
            for version in candidates
            if await self._version_owner(version) == (agent, domain)
        ]
        return matched[0] if len(matched) == 1 else None

    async def _version_owner(self, version_id: str) -> tuple[str, str] | None:
        """``(agent_id, domain_id)`` of a catalog agent version in the caller's scope, else
        ``None`` (no catalog, not visible, not a version, or the read failed)."""
        catalog = self._src.catalog
        if catalog is None:
            return None
        try:
            entity = await catalog.get_entity(self._src.scope, version_id)
        except Exception as exc:
            _LOG.warning("trail catalog read failed", extra={"error_type": type(exc).__name__})
            return None
        domain = _text(entity.domain_id) if isinstance(entity, AgentVersion) else None
        if not isinstance(entity, AgentVersion) or domain is None:
            return None
        return entity.agent_id, domain

    async def _intents(
        self, customer: str, domain: str, canonical: str
    ) -> tuple[list[StoredIntent], list[StoredIntent], bool]:
        """Every ``agent_version_approve`` intent of the domain and the ``agent_version_suspend``
        intents whose evidence names the violation (bounded pages)."""
        store = self._src.intents
        if store is None:
            return [], [], False
        approvals: list[StoredIntent] = []
        fixes: list[StoredIntent] = []
        cursor: str | None = None
        cut = False
        try:
            for page_number in range(_INTENT_PAGES):
                page = await store.list(customer, domain, cursor=cursor, limit=_INTENT_PAGE)
                for item in page.items:
                    kind = item.intent.action_kind
                    if kind == _KIND_APPROVE:
                        approvals.append(item)
                    elif kind == _KIND_SUSPEND and any(
                        canonical in (e.ref, e.evidence_id) for e in item.intent.evidence
                    ):
                        fixes.append(item)
                cursor = page.next_cursor
                if cursor is None:
                    break
                cut = page_number + 1 == _INTENT_PAGES
        except Exception as exc:
            _LOG.warning("trail intent scan failed", extra={"error_type": type(exc).__name__})
            return [], [], True
        return approvals, fixes, cut

    async def _decisions(self, intent: StoredIntent | None) -> list[ImmutableDecision]:
        if intent is None or intent.review_item_id is None or self._src.hitl is None:
            return []
        try:
            return await self._src.hitl.decisions(intent.review_item_id)
        except Exception as exc:
            _LOG.warning("trail decision read failed", extra={"error_type": type(exc).__name__})
            return []

    async def _deliveries(
        self, customer: str, canonical: str
    ) -> tuple[list[NotificationDelivery], bool]:
        outbox = self._src.outbox
        if outbox is None:
            return [], False
        try:
            rows = await outbox.list_deliveries(customer, limit=_DELIVERY_SCAN, newest_first=True)
        except Exception as exc:
            _LOG.warning("trail delivery read failed", extra={"error_type": type(exc).__name__})
            return [], True
        matching: list[NotificationDelivery] = [
            row.delivery
            for row in rows
            if row.delivery.subject.canonical_id == canonical
            and row.delivery.event_class.root == _EVENT_OPENED
        ]
        return matching, len(rows) >= _DELIVERY_SCAN

    async def _entity_time(self, version_id: str | None) -> str | None:
        catalog = self._src.catalog
        if catalog is None or version_id is None:
            return None
        try:
            entity = await catalog.get_entity(self._src.scope, version_id)
        except Exception as exc:
            _LOG.warning("trail catalog read failed", extra={"error_type": type(exc).__name__})
            return None
        created = getattr(entity, "created_at", None)
        return _ts(created)

    # -- audit gathering ---------------------------------------------------------------------

    async def _gather_audit(
        self,
        gathered: _Gathered,
        stored: StoredViolation,
        canonical: str,
        interactions: Sequence[InteractionRecord],
        intents: Sequence[tuple[StoredIntent | None, Sequence[ImmutableDecision]]],
    ) -> None:
        violation = stored.violation
        customer = violation.customer_id.root
        try:
            domain_chain = domain_audit_chain_id(customer, violation.domain_id.root)
            policy_chain = governance_policy_chain_id(customer)
        except Exception:
            gathered.degraded = True
            return
        if self._src.search is None or self._src.audit is None:
            gathered.degraded = True
            return

        def is_open(r: AuditRecord) -> bool:
            return r.operation == _OP_VIOLATION_OPEN and _subject(r) == canonical

        def is_resolve(r: AuditRecord) -> bool:
            return r.operation == _OP_VIOLATION_RESOLVE and _subject(r) == canonical

        await self._probe(gathered, policy_chain, violation.correlation_id, None, is_open)
        if not any(is_open(r) for r in gathered.records.values()):
            await self._probe(gathered, policy_chain, None, _OP_VIOLATION_OPEN, is_open)
        if violation.status == "resolved":
            await self._probe(gathered, policy_chain, None, _OP_VIOLATION_RESOLVE, is_resolve)

        for intent, decisions in intents:
            if intent is None:
                continue
            submit_target = (
                intent.intent.target.canonical_id
                if intent.intent.action_kind == _KIND_APPROVE
                else None
            )
            keep = _intent_predicate(intent.intent_id, submit_target)
            correlations = [intent.intent.correlation_id.root]
            correlations.extend(d.correlation_id for d in decisions)
            for correlation in dict.fromkeys(correlations):
                await self._probe(gathered, domain_chain, correlation, None, keep)

        # Interactions last: a cut at the audit cap then drops capture records, not the chain.
        interaction_ids = {r.interaction_id.root for r in interactions}
        for correlation in dict.fromkeys(r.correlation_id for r in interactions):

            def is_capture(r: AuditRecord) -> bool:
                return r.operation == _OP_CAPTURE and _tail_id(_subject(r)) in interaction_ids

            await self._probe(gathered, domain_chain, correlation, None, is_capture)

    async def _probe(
        self,
        gathered: _Gathered,
        chain_id: str,
        correlation_id: str | None,
        operation: str | None,
        keep: Callable[[AuditRecord], bool],
    ) -> None:
        search = self._src.search
        if search is None:
            return
        flt = AuditSearchFilter(
            since=_SEARCH_SINCE,
            until=_SEARCH_UNTIL,
            operation=operation,
            correlation_id=correlation_id,
        )
        try:
            hits = await search.search(chain_id, flt, before=None, limit=_PROBE_LIMIT)
        except Exception as exc:
            _LOG.warning("trail audit probe failed", extra={"error_type": type(exc).__name__})
            gathered.degraded = True
            return
        if len(hits) >= _PROBE_LIMIT:
            gathered.truncated = True
        for record in hits:
            if not keep(record) or record.audit_id.root in gathered.records:
                continue
            if len(gathered.records) >= MAX_AUDIT_RECORDS:
                gathered.truncated = True
                return
            gathered.records[record.audit_id.root] = record

    async def _verify(self, records: Sequence[AuditRecord], gathered: _Gathered) -> bool:
        """``verify_chain`` over every gathered record, per chain, as contiguous runs."""
        repository = self._src.audit
        if repository is None or not records:
            return False
        by_chain: dict[str, dict[int, AuditRecord]] = defaultdict(dict)
        for record in records:
            by_chain[record.chain_id][record.sequence] = record
        ok = True
        segments_left = _MAX_SEGMENTS
        for chain_id, by_sequence in by_chain.items():
            low, high = min(by_sequence), max(by_sequence)
            try:
                if high - low + 1 <= MAX_RANGE - 1:
                    ok &= await self._verify_run(repository, chain_id, low, high)
                    segments_left -= 1
                    continue
                for first, last in _contiguous(sorted(by_sequence)):
                    if segments_left <= 0:
                        gathered.truncated = True
                        break
                    segments_left -= 1
                    ok &= await self._verify_run(repository, chain_id, first, last)
            except Exception as exc:
                _LOG.warning(
                    "trail chain verification failed", extra={"error_type": type(exc).__name__}
                )
                return False
        return ok

    @staticmethod
    async def _verify_run(
        repository: AuditRepository, chain_id: str, first: int, last: int
    ) -> bool:
        """Read ``first - 1 .. last`` (the predecessor anchors the run) and verify it."""
        start = max(first - 1, 0)
        rows = await repository.read_range(chain_id, start=start, limit=last - start + 1)
        anchor: str | None = None
        run: list[AuditRecord] = []
        for row in rows:
            if row.sequence < first:
                anchor = row.record_hash.root
            else:
                run.append(row)
        if not run or run[0].sequence != first or run[-1].sequence != last:
            return False
        if first > 0 and anchor is None:
            return False
        result = verify_chain(run, chain_id=chain_id, start_sequence=first, anchor_hash=anchor)
        return result.ok and len(run) == last - first + 1

    # -- steps -------------------------------------------------------------------------------

    def _registered(
        self,
        version_id: str | None,
        entity_time: str | None,
        records: Sequence[AuditRecord],
    ) -> TrailStep:
        submits = _by_op(records, _OP_APPROVE_SUBMIT)
        if version_id is None or (entity_time is None and not submits):
            return _missing("registered")
        at = entity_time or _first_time(submits)
        return _step(
            "registered",
            "present",
            at=at,
            records=submits,
            actor=_actor_of(submits),
            refs=[version_id],
        )

    def _approved(
        self,
        approve: StoredIntent | None,
        decisions: Sequence[ImmutableDecision],
        records: Sequence[AuditRecord],
    ) -> TrailStep:
        if approve is None:
            return _missing("approved")
        mine = _of_intent(records, approve.intent_id, (*_OPS_APPROVAL, _OP_EXECUTE))
        status = _execution_status(approve)
        if status == "missing":
            return _missing("approved")
        approved = _approved_decision(decisions)
        actor = (
            approved.reviewer.principal_pseudonym
            if approved is not None
            else approve.intent.actor.principal_pseudonym
        )
        return _step(
            "approved",
            status,
            at=_ts(approve.intent.state_changed_at),
            records=mine,
            actor=actor,
            refs=[approve.intent_id],
        )

    def _captured(
        self, interactions: Sequence[InteractionRecord], records: Sequence[AuditRecord]
    ) -> TrailStep:
        if not interactions:
            return _missing("captured")
        stored = [r for r in interactions if r.redaction_state != "redaction_failed"]
        mine = _by_op(records, _OP_CAPTURE)
        refs = [r.interaction_id.root for r in interactions][:_MAX_VISIBLE_REFS]
        at = min((_ts(r.captured_at) or "" for r in interactions), default=None) or None
        return _step(
            "captured",
            "present" if stored else "failed",
            at=at,
            records=mine,
            actor=_actor_of(mine),
            refs=refs,
        )

    def _classified(
        self, interactions: Sequence[InteractionRecord], records: Sequence[AuditRecord]
    ) -> TrailStep:
        if not interactions:
            return _missing("classified")
        classified = [
            r
            for r in interactions
            if r.redaction_state != "redaction_failed" and (r.findings_summary or [])
        ]
        if not classified:
            if any(r.redaction_state == "redaction_failed" for r in interactions):
                return _step(
                    "classified",
                    "failed",
                    at=_ts(interactions[0].captured_at),
                    records=[],
                    actor=None,
                    refs=[r.interaction_id.root for r in interactions][:_MAX_VISIBLE_REFS],
                )
            return _missing("classified")
        mine = _by_op(records, _OP_CAPTURE)
        return _step(
            "classified",
            "present",
            at=min(_ts(r.captured_at) or "" for r in classified) or None,
            records=mine,
            actor=_actor_of(mine),
            refs=[r.interaction_id.root for r in classified][:_MAX_VISIBLE_REFS],
        )

    def _opened(
        self, stored: StoredViolation, canonical: str, records: Sequence[AuditRecord]
    ) -> TrailStep:
        violation = stored.violation
        mine = [r for r in _by_op(records, _OP_VIOLATION_OPEN) if _subject(r) == canonical]
        return _step(
            "violation_opened",
            "present",
            at=_ts(violation.first_seen_at),
            records=mine,
            actor=_actor_of(mine),
            refs=[canonical],
        )

    def _notified(
        self, deliveries: Sequence[NotificationDelivery], records: Sequence[AuditRecord]
    ) -> TrailStep:
        delivered = [d for d in deliveries if d.status == "delivered"]
        dead = [d for d in deliveries if d.status in ("failed", "dead_lettered")]
        if delivered:
            chosen = delivered
            status: StepStatus = "present"
        elif dead:
            chosen = dead
            status = "failed"
        else:
            return _missing("notified")
        known = {r.audit_id.root: r for r in records}
        mine = [
            known[d.source_audit_id.root]
            for d in chosen
            if d.source_audit_id is not None and d.source_audit_id.root in known
        ]
        at = min(_ts(d.delivered_at) or _ts(d.created_at) or "" for d in chosen)
        refs = [d.notification_id.root for d in chosen][:_MAX_VISIBLE_REFS]
        return _step("notified", status, at=at or None, records=mine, actor=None, refs=refs)

    def _fix_proposed(
        self, suspend: StoredIntent | None, records: Sequence[AuditRecord]
    ) -> TrailStep:
        if suspend is None:
            return _missing("fix_proposed")
        mine = _of_intent(records, suspend.intent_id, (_OP_DRAFT,))
        return _step(
            "fix_proposed",
            "present",
            at=_ts(suspend.intent.created_at),
            records=mine,
            actor=suspend.intent.actor.principal_pseudonym,
            refs=[suspend.intent_id],
        )

    def _fix_approved(
        self,
        suspend: StoredIntent | None,
        decisions: Sequence[ImmutableDecision],
        records: Sequence[AuditRecord],
    ) -> TrailStep:
        if suspend is None or not decisions:
            return _missing("fix_approved")
        mine = _of_intent(records, suspend.intent_id, _OPS_APPROVAL)
        approved = _approved_decision(decisions)
        if approved is None:
            decision = decisions[-1]
            if decision.decision != "rejected":
                return _missing("fix_approved")
            return _step(
                "fix_approved",
                "failed",
                at=_ts(decision.decided_at),
                records=mine,
                actor=decision.reviewer.principal_pseudonym,
                refs=[suspend.intent_id],
            )
        return _step(
            "fix_approved",
            "present",
            at=_ts(approved.decided_at),
            records=mine,
            actor=approved.reviewer.principal_pseudonym,
            refs=[suspend.intent_id, approved.decision_id.root],
        )

    def _fix_verified(
        self, suspend: StoredIntent | None, records: Sequence[AuditRecord]
    ) -> TrailStep:
        if suspend is None:
            return _missing("fix_verified")
        status = _execution_status(suspend)
        if status == "missing":
            return _missing("fix_verified")
        mine = _of_intent(records, suspend.intent_id, (_OP_EXECUTE,))
        return _step(
            "fix_verified",
            status,
            at=_ts(suspend.intent.state_changed_at),
            records=mine,
            actor=_actor_of(mine),
            refs=[suspend.intent_id],
        )

    def _resolved(
        self, stored: StoredViolation, canonical: str, records: Sequence[AuditRecord]
    ) -> TrailStep:
        violation = stored.violation
        resolution = violation.resolution
        if violation.status != "resolved" or resolution is None:
            return _missing("violation_resolved")
        mine = [r for r in _by_op(records, _OP_VIOLATION_RESOLVE) if _subject(r) == canonical]
        refs = [canonical]
        if resolution.intent_id is not None:
            refs.append(resolution.intent_id.root)
        return _step(
            "violation_resolved",
            "present",
            at=_ts(resolution.resolved_at),
            records=mine,
            actor=_actor_of(mine),
            refs=refs,
        )


# -- helpers --------------------------------------------------------------------------------


def _subject(record: AuditRecord) -> str:
    return record.subject.target.canonical_id if record.subject is not None else ""


def _target(intent: StoredIntent) -> str:
    return intent.intent.target.canonical_id


def _type_of(canonical_id: str) -> str:
    """The type segment of ``<cloud>:<customer>:<source>:<type>:<id>`` ('' when malformed)."""
    segments = canonical_id.split(":", 4)
    return segments[3] if len(segments) == 5 else ""


def _text(value: object) -> str | None:
    """The string inside a (possibly nested) contract id ``RootModel``, else ``None``."""
    for _ in range(4):  # catalog ids nest RootModels a couple of levels deep
        if isinstance(value, str) or value is None:
            break
        value = getattr(value, "root", None)
    return value if isinstance(value, str) else None


def _intent_predicate(intent_id: str, submit_target: str | None) -> Callable[[AuditRecord], bool]:
    """Records of this intent, plus (approve intents) the submission naming the same target."""

    def keep(record: AuditRecord) -> bool:
        if record.intent_id is not None and record.intent_id.root == intent_id:
            return True
        return (
            submit_target is not None
            and record.operation == _OP_APPROVE_SUBMIT
            and _subject(record) == submit_target
        )

    return keep


def _by_op(records: Iterable[AuditRecord], operation: str) -> list[AuditRecord]:
    return [r for r in records if r.operation == operation]


def _of_intent(
    records: Iterable[AuditRecord], intent_id: str, operations: Sequence[str]
) -> list[AuditRecord]:
    return [
        r
        for r in records
        if r.intent_id is not None and r.intent_id.root == intent_id and r.operation in operations
    ]


def _first_time(records: Sequence[AuditRecord]) -> str | None:
    return min((r.recorded_at.root for r in records), default=None)


def _actor_of(records: Sequence[AuditRecord]) -> str | None:
    ordered = sorted(records, key=lambda r: (r.recorded_at.root, r.sequence))
    return ordered[0].actor.principal_pseudonym if ordered else None


def _approved_decision(decisions: Sequence[ImmutableDecision]) -> ImmutableDecision | None:
    for decision in decisions:
        if decision.decision == "approved":
            return decision
    return None


def _execution_status(stored: StoredIntent) -> StepStatus:
    """``present`` for a succeeded intent whose read-back matched; ``failed`` for an intent that
    ended badly or succeeded without a matching read-back; ``missing`` while it is still open."""
    if stored.state == "succeeded":
        execution = stored.execution
        return "present" if execution is not None and execution.verify_matched is True else "failed"
    if stored.state in _BAD_INTENT_STATES:
        return "failed"
    return "missing"


def _contiguous(sequences: Sequence[int]) -> Iterable[tuple[int, int]]:
    start = previous = sequences[0]
    for value in sequences[1:]:
        if value != previous + 1:
            yield start, previous
            start = value
        previous = value
    yield start, previous


def _missing(name: StepName) -> TrailStep:
    return TrailStep(step=name, status="missing")


def _step(
    name: StepName,
    status: StepStatus,
    *,
    at: str | None,
    records: Sequence[AuditRecord],
    actor: str | None,
    refs: Sequence[str],
) -> TrailStep:
    ordered = sorted(records, key=lambda r: (r.recorded_at.root, r.chain_id, r.sequence))
    return TrailStep(
        step=name,
        status=status,
        at=at,
        audit_ids=[r.audit_id.root for r in ordered][:MAX_AUDIT_RECORDS],
        actor=actor,
        refs=list(refs),
    )
