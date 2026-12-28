"""The audit record of a decision is found again from the chain (issue #435)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore, build_after, make_subject
from neurosphere_core.hitl import DecisionLog, ImmutableDecision, InMemoryDecisionStore
from neurosphere_core.hitl.auditing import audit_context

from .hitl_helpers import (
    CHAIN,
    CHECKER,
    CHECKER_ID,
    CONFIRMATION,
    SCOPE_HASH,
    T0,
    THIRD,
    build,
    open_maker_checker,
)


class SteppingClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now


class CountingAuditStore(InMemoryAuditStore):
    reads = 0

    async def query_range(self, chain_id: str, start: int, stop: int) -> list[dict[str, object]]:
        self.reads += 1
        return await super().query_range(chain_id, start, stop)


async def _decided() -> tuple[ImmutableDecision, str, str]:
    """A real maker-checker decision plus its item's customer and domain."""
    harness = build()
    item = await open_maker_checker(harness)
    decision = await harness.service.decide(
        item.item_id,
        CHECKER_ID,
        CHECKER,
        "approved",
        "checked",
        CONFIRMATION,
        T0,
        "corr-decide-1",
        scope_hash=SCOPE_HASH,
    )
    found = await harness.service.decision_audit_id(item, decision)
    records = [
        r
        for r in await harness.audit.read_range(CHAIN, start=0, limit=100)
        if r.operation == "hitl.decision.maker_checker" and r.kind == "after"
    ]
    assert [r.audit_id.root for r in records] == [found]
    assert found != decision.decision_id.root
    return decision, item.customer_id, item.domain_id


async def _noise(audit: AuditRepository, clock: SteppingClock, count: int, step: timedelta) -> None:
    ctx = audit_context(
        actor=THIRD,
        scope_hash=SCOPE_HASH,
        correlation_id="corr-noise",
        operation="noise.write",
        channel="rest",
    )
    subject = make_subject("commercial:contoso:neurosphere:thing:n1", "thing")
    for _ in range(count):
        clock.now += step
        await audit.append(CHAIN, build_after(ctx, subject, result="succeeded", verified=True))


async def test_the_id_is_the_succeeded_after_record_of_the_decision() -> None:
    await _decided()


@pytest.mark.parametrize("newer", [0, 150, 900])
async def test_an_older_decision_is_found_without_scanning_the_chain(newer: int) -> None:
    decision, customer, domain = await _decided()
    decided = datetime.fromisoformat(decision.decided_at.root)
    store, clock = CountingAuditStore(), SteppingClock(decided - timedelta(days=2))
    audit = AuditRepository(store, clock=clock)
    log = DecisionLog(audit, InMemoryDecisionStore())
    await _noise(audit, clock, 500, timedelta(minutes=5))
    clock.now = decided
    await log.append(
        decision,
        cloud="commercial",
        customer_id=customer,
        domain_id=domain,
        scope_hash=SCOPE_HASH,
    )
    await _noise(audit, clock, newer, timedelta(minutes=5))
    store.reads = 0

    found = await log.audit_id_of(decision, customer_id=customer, domain_id=domain)

    record = (await audit.read_range(CHAIN, start=501, limit=1))[0]
    assert (record.kind, record.audit_id.root) == ("after", found)
    assert store.reads < 16


async def test_a_decision_without_a_record_has_no_id() -> None:
    decision, customer, domain = await _decided()
    clock = SteppingClock(datetime(2026, 1, 1, tzinfo=UTC))
    audit = AuditRepository(InMemoryAuditStore(), clock=clock)
    log = DecisionLog(audit, InMemoryDecisionStore())
    assert await log.audit_id_of(decision, customer_id=customer, domain_id=domain) is None
    await _noise(audit, clock, 450, timedelta(days=2))
    assert await log.audit_id_of(decision, customer_id=customer, domain_id=domain) is None


async def test_an_altered_decision_does_not_match_the_record() -> None:
    harness = build()
    item = await open_maker_checker(harness)
    decision = await harness.service.decide(
        item.item_id,
        CHECKER_ID,
        CHECKER,
        "rejected",
        "no",
        CONFIRMATION,
        T0,
        "corr-decide-1",
        scope_hash=SCOPE_HASH,
    )
    forged = ImmutableDecision.model_validate(
        {**decision.model_dump(mode="json"), "decision": "approved"}
    )
    assert await harness.service.decision_audit_id(item, decision) is not None
    assert await harness.service.decision_audit_id(item, forged) is None
