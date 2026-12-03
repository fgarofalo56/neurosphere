"""A verified ``agent_version_suspend`` resolves the violations it fixed (PRP-109 item 4c, D3).

The real ``PlatformControlExecutor`` runs an approved suspend whose evidence names policy
violations. After the pass reports ``succeeded`` with ``verify_matched``, every violation named
is ``resolved`` with ``resolution.intent_id`` = the intent and an audited
``govpolicy.violation_resolve`` on ``<customer>.governance-policy``. An unverified, failed or
rolled-back suspend, and an approve, resolve nothing; evidence outside the intent's scope is
refused; a rerun is a no-op; and a resolve failure never changes the action's outcome.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from neurosphere_connector.write import (
    ApplyResult,
    DryRunResult,
    OperationCheck,
    RollbackResult,
    VerifyResult,
    WriteRequest,
    WriteTargetRegistry,
)
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from neurosphere_core.governance.policy import (
    InMemoryViolationStore,
    dedup_key,
    governance_policy_chain_id,
    violation_canonical_id,
)
from neurosphere_core.governance.policy.models import PolicyViolationEvidence, TargetRef
from neurosphere_core.governance.policy.store import (
    FIX_VERIFIED,
    FixResolution,
    StoredViolation,
    ViolationObservation,
)
from neurosphere_workers.actions.platform_control import (
    FIX_RESOLVE_METRIC,
    PlatformControlConnector,
    PlatformControlExecutor,
    ViolationFixResolver,
)

from .pc_target_support import (
    CLOUD,
    CUSTOMER,
    DOMAIN,
    OTHER_DOMAIN,
    Harness,
    World,
    make_world,
    synthetic_id,
)

_OP = "govpolicy.violation_resolve"


def _observation(world: World, rule: str, domain: str = DOMAIN) -> ViolationObservation:
    return ViolationObservation(
        cloud="commercial",
        customer_id=CUSTOMER,
        domain_id=domain,
        policy_id="pii-guard",
        policy_version=1,
        rule_id=rule,
        rule_kind="content_rule",
        severity="high",
        subject=TargetRef(canonical_id=str(world.agent.agent_id), entity_type="agent"),
        evidence_class="detected_content",
        evidence=(
            PolicyViolationEvidence.model_validate(
                {
                    "evidence_kind": "interaction_record",
                    "ref": f"{CLOUD}:{CUSTOMER}:neurosphere:interaction:i-0001",
                    "observed_at": "2026-12-01T09:00:00Z",
                }
            ),
        ),
        run_id=synthetic_id(),
        correlation_id="corr-fix",
    )


async def _violation(world: World, rule: str, domain: str = DOMAIN) -> StoredViolation:
    obs = _observation(world, rule, domain)
    key = dedup_key(obs.policy_id, obs.rule_id, obs.subject.canonical_id, obs.evidence_class)
    made = await world.violations.upsert_observed(key, obs, now=datetime.now(UTC))
    return made.stored


def canonical(stored: StoredViolation) -> str:
    return violation_canonical_id(CLOUD, CUSTOMER, stored.violation.violation_id.root)


async def _status(world: World, stored: StoredViolation, domain: str = DOMAIN) -> Any:
    found = await world.violations.get(CUSTOMER, domain, stored.violation.violation_id.root)
    assert found is not None
    return found.violation


async def _records(world: World) -> list[Any]:
    return await world.audit.read_range(governance_policy_chain_id(CUSTOMER), start=0, limit=200)


def _executor(h: Harness, connector: object) -> PlatformControlExecutor:
    registry = WriteTargetRegistry()
    registry.register(connector)
    return PlatformControlExecutor(
        h.service, registry, approvals=h.approvals, execution_control=h.control, worker_id="fix-1"
    )


async def _suspend(world: World, h: Harness, *evidence: str, connector: object = None) -> Any:
    key = await h.approved(world.change("agent_version_suspend"), evidence=evidence)
    report = await _executor(h, connector or world.connector).execute(key)
    return key, report


async def test_a_verified_suspend_resolves_every_evidence_violation() -> None:
    world, h = await make_world(), Harness()
    first = await _violation(world, "pii-content")
    second = await _violation(world, "pii-content-2")
    excepted = await world.violations.set_exception(
        CUSTOMER, DOMAIN, second.violation.violation_id.root, synthetic_id(), if_match=second.etag
    )

    key, report = await _suspend(world, h, canonical(first), canonical(excepted))

    assert (report.outcome, report.state) == ("succeeded", "succeeded")
    stored = await h.current(key)
    assert stored.execution is not None and stored.execution.verify_matched is True
    records = await _records(world)
    for violation in (first, excepted):
        v = await _status(world, violation)
        assert v.status == "resolved"
        assert v.resolution is not None
        assert v.resolution.reason_code.root == FIX_VERIFIED
        assert v.resolution.intent_id is not None and v.resolution.intent_id.root == key.intent_id
        mine = [
            r
            for r in records
            if r.operation == _OP
            and r.subject is not None
            and r.subject.target.canonical_id == canonical(violation)
        ]
        assert [r.kind for r in mine] == ["before", "after"]
        assert all(r.intent_id is not None and r.intent_id.root == key.intent_id for r in mine)
        after = mine[1]
        assert after.outcome is not None and after.outcome.result == "succeeded"
        assert after.outcome.verified is True
        # the resolution points at the audit record written before the change
        assert v.resolution.audit_id is not None
        assert v.resolution.audit_id.root == mine[0].audit_id.root
    v2 = await _status(world, excepted)
    assert v2.exception_id is not None  # the exception link is kept
    assert "was_excepted" in str(
        next(
            r.outcome.detail
            for r in records
            if r.kind == "after"
            and r.operation == _OP
            and r.subject is not None
            and r.subject.target.canonical_id == canonical(excepted)
        )
    )


async def test_an_approve_resolves_nothing() -> None:
    world, h = await make_world(), Harness()
    violation = await _violation(world, "pii-content")
    key = await h.approved(world.change("agent_version_approve"), evidence=(canonical(violation),))

    report = await _executor(h, world.connector).execute(key)

    assert report.outcome == "succeeded"
    assert (await _status(world, violation)).status == "open"
    assert [r for r in await _records(world) if r.operation == _OP] == []


class _Wrapped:
    """The real connector with one call changed; keeps ``fix_resolver`` so the executor finds
    the resolver exactly as it would on the real connector."""

    def __init__(self, inner: PlatformControlConnector, *, mismatch: bool = False) -> None:
        self.inner = inner
        self.mismatch = mismatch
        self.fail_apply = not mismatch

    @property
    def manifest(self) -> Any:
        return self.inner.manifest

    @property
    def advisory(self) -> bool:
        return False

    @property
    def fix_resolver(self) -> ViolationFixResolver | None:
        return self.inner.fix_resolver

    async def dry_run(self, request: WriteRequest) -> DryRunResult:
        return await self.inner.dry_run(request)

    async def apply(self, request: WriteRequest) -> ApplyResult:
        if self.fail_apply:
            raise ForbiddenError("refused for the test", reason="worker_scope_denied")
        return await self.inner.apply(request)

    async def verify(self, request: WriteRequest) -> VerifyResult:
        real = await self.inner.verify(request)
        if not self.mismatch:
            return real
        forced = OperationCheck(op="test", path="/forced", matched=False, observed=None)
        return real.model_copy(update={"checks": (*real.checks, forced)})

    async def rollback(self, applied: ApplyResult) -> RollbackResult:
        return await self.inner.rollback(applied)


@pytest.mark.parametrize(("mismatch", "outcome"), [(True, "rolled_back"), (False, "failed")])
async def test_an_unverified_failed_or_rolled_back_suspend_resolves_nothing(
    mismatch: bool, outcome: str
) -> None:
    world, h = await make_world(), Harness()
    violation = await _violation(world, "pii-content")

    _, report = await _suspend(
        world, h, canonical(violation), connector=_Wrapped(world.connector, mismatch=mismatch)
    )

    assert report.outcome == outcome
    assert (await _status(world, violation)).status == "open"
    assert [r for r in await _records(world) if r.operation == _OP] == []


async def test_evidence_outside_the_intent_scope_is_refused() -> None:
    world, h = await make_world(), Harness()
    elsewhere = await _violation(world, "pii-content", domain=OTHER_DOMAIN)
    mine = await _violation(world, "pii-content-2")
    vid = mine.violation.violation_id.root
    foreign = [
        canonical(elsewhere),  # same customer, another domain: not in the intent's partition
        f"government:{CUSTOMER}:neurosphere:policy_violation:{vid}",  # another cloud
        f"{CLOUD}:globex:neurosphere:policy_violation:{vid}",  # another customer
    ]
    # the draft path refuses these (PRP-108); the executor must not trust that, so the
    # intent is drafted with them directly here
    key, report = await _suspend(world, h, *foreign)

    assert report.outcome == "succeeded"  # the suspension itself stands
    assert (await _status(world, elsewhere, OTHER_DOMAIN)).status == "open"
    assert (await _status(world, mine)).status == "open"
    resolver = world.connector.fix_resolver
    assert resolver is not None
    fix = await resolver.resolve(await h.current(key))
    assert fix.resolved == () and len(fix.refused) == 3


async def test_a_rerun_is_idempotent() -> None:
    world, h = await make_world(), Harness()
    violation = await _violation(world, "pii-content")
    key, report = await _suspend(world, h, canonical(violation))
    assert report.outcome == "succeeded"
    count = len(await _records(world))
    resolver = world.connector.fix_resolver
    assert resolver is not None

    again = await resolver.resolve(await h.current(key))

    assert again.resolved == () and again.already_resolved == (
        violation.violation.violation_id.root,
    )
    assert len(await _records(world)) == count  # nothing new audited
    resolution = (await _status(world, violation)).resolution
    assert resolution is not None and resolution.intent_id is not None
    assert resolution.intent_id.root == key.intent_id


class _FailingResolve(InMemoryViolationStore):
    async def resolve_fixed(self, **kw: Any) -> FixResolution:
        raise DependencyTransientError("store down", reason="govpolicy_store_unavailable")


async def test_a_resolve_failure_does_not_change_the_action_outcome() -> None:
    world, h = await make_world(violations=_FailingResolve()), Harness()
    violation = await _violation(world, "pii-content")

    key, report = await _suspend(world, h, canonical(violation))

    assert (report.outcome, report.reason, report.state) == ("succeeded", None, "succeeded")
    entity = await world.catalog.get_entity(world.scope, world.agent.id)
    assert isinstance(entity, AgentVersion)
    assert entity.approval is not None and entity.approval.state.root == "suspended"
    assert (await _status(world, violation)).status == "open"  # left for the evaluator
    mine = [r for r in await _records(world) if r.operation == _OP]
    assert [r.kind for r in mine] == ["before", "after"]
    assert mine[1].outcome is not None and mine[1].outcome.result == "failed"
    assert mine[1].outcome.detail == "refused=govpolicy_store_unavailable"
    stored = await h.current(key)
    assert stored.state == "succeeded"


async def test_an_unreadable_store_never_raises_out_of_the_executor() -> None:
    store = InMemoryViolationStore()
    world, h = await make_world(violations=store), Harness()
    violation = await _violation(world, "pii-content")
    store.backend.fail_with(DependencyTransientError("down", reason="govpolicy_store_unavailable"))

    _, report = await _suspend(world, h, canonical(violation))

    assert report.outcome == "succeeded"
    assert [r for r in await _records(world) if r.operation == _OP] == []


async def test_the_resolver_skips_an_intent_that_is_not_a_verified_suspend() -> None:
    world, h = await make_world(), Harness()
    violation = await _violation(world, "pii-content")
    key = await h.approved(world.change("agent_version_suspend"), evidence=(canonical(violation),))
    resolver = world.connector.fix_resolver
    assert resolver is not None

    fix = await resolver.resolve(await h.current(key))  # still executing, never verified

    assert fix.skipped == "not_succeeded"
    assert (await _status(world, violation)).status == "open"


async def test_no_violation_store_means_no_resolver() -> None:
    world = await make_world()
    stores = world.stores()
    without = type(stores)(
        **{**{f: getattr(stores, f) for f in stores.__dataclass_fields__}, "violations": None}
    )
    assert without.build().fix_resolver is None
    assert world.connector.fix_resolver is not None
    assert FIX_RESOLVE_METRIC == "ns.platform_control.fix_resolve"
