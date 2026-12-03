"""``ViolationStore.resolve_fixed`` and the no-reopen rule (PRP-109 item 4c, defect D3).

One contract run against the in-memory store and the Cosmos store over the in-process fake
container: a verified fix resolves a violation with its intent id, idempotently and ETag-safe,
never outside the fix's cloud, customer and domain; an ``excepted`` violation is resolved and
keeps its exception link; and a later evaluator observation that only repeats the fixed
record's pre-fix event evidence does NOT open a new violation, while a new event does.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pytest
from neurosphere_core.governance.policy import (
    CosmosViolationStore,
    GovernancePolicyStaleError,
    InMemoryDocumentBackend,
    InMemoryViolationStore,
    ViolationStore,
    dedup_key,
)
from neurosphere_core.governance.policy.models import PolicyViolationEvidence
from neurosphere_core.governance.policy.store import (
    FIX_VERIFIED,
    PARTITION_KEY_PATHS,
    DocumentConflictError,
    ViolationObservation,
)

from .builders import CUSTOMER, DOMAIN, OTHER_DOMAIN, SUBJECT, T0, new_uuid, observation, target
from .fake_container import FakeContainer

INTENT = "00000009-0000-4000-8000-000000000009"
AUDIT = "0000000a-0000-4000-8000-00000000000a"
POLICY = "support-governance"
RULE = "pii-content"
CLASS = "detected_content"


def _interaction(n: int) -> str:
    return f"commercial:acme:neurosphere:interaction:i-{n:04d}"


def content_observation(
    *interactions: int, kind: str = "interaction_record"
) -> ViolationObservation:
    return ViolationObservation(
        cloud="commercial",
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        policy_id=POLICY,
        policy_version=1,
        rule_id=RULE,
        rule_kind="content_rule",
        severity="high",
        subject=target(SUBJECT),
        evidence_class=CLASS,
        evidence=tuple(
            PolicyViolationEvidence.model_validate(
                {
                    "evidence_kind": kind,
                    "ref": _interaction(n) if kind == "interaction_record" else SUBJECT,
                    # the evaluator stamps its run time here, never the event time
                    "observed_at": "2026-11-20T09:00:00Z",
                }
            )
            for n in interactions
        ),
        run_id=new_uuid(),
        correlation_id="corr-fix",
    )


KEY = dedup_key(POLICY, RULE, SUBJECT, CLASS)


@pytest.fixture(params=["memory", "cosmos-fake"])
def violations(request: pytest.FixtureRequest) -> ViolationStore:
    if request.param == "memory":
        return InMemoryViolationStore(InMemoryDocumentBackend())
    return CosmosViolationStore(FakeContainer(PARTITION_KEY_PATHS))  # type: ignore[arg-type]


async def _resolve(store: ViolationStore, violation_id: str, **kw: Any) -> Any:
    args: dict[str, Any] = {
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN,
        "violation_id": violation_id,
        "intent_id": INTENT,
        "audit_id": AUDIT,
        "now": T0 + timedelta(minutes=10),
    }
    args.update(kw)
    return await store.resolve_fixed(**args)


async def test_a_verified_fix_resolves_with_its_intent_id(violations: ViolationStore) -> None:
    made = await violations.upsert_observed(KEY, content_observation(1, 2), now=T0)
    vid = made.stored.violation.violation_id.root

    result = await _resolve(violations, vid)

    assert result.outcome == "resolved"
    assert not result.was_excepted
    v = result.stored.violation
    assert v.status == "resolved"
    assert v.resolution is not None
    assert v.resolution.reason_code.root == FIX_VERIFIED
    assert v.resolution.intent_id is not None and v.resolution.intent_id.root == INTENT
    assert v.resolution.audit_id is not None and v.resolution.audit_id.root == AUDIT
    assert v.resolution.resolved_at.root == "2026-11-20T09:10:00Z"
    read = await violations.get(CUSTOMER, DOMAIN, vid)
    assert read is not None and read.violation == v


async def test_a_rerun_is_a_no_op(violations: ViolationStore) -> None:
    made = await violations.upsert_observed(KEY, content_observation(1), now=T0)
    vid = made.stored.violation.violation_id.root
    first = await _resolve(violations, vid)

    again = await _resolve(violations, vid, intent_id="0000000b-0000-4000-8000-00000000000b")

    assert again.outcome == "already_resolved"
    assert again.stored.etag == first.stored.etag  # nothing written
    resolution = again.stored.violation.resolution
    assert resolution is not None and resolution.intent_id is not None
    assert resolution.intent_id.root == INTENT  # the first fix keeps the credit


async def test_an_excepted_violation_is_resolved_and_keeps_its_exception(
    violations: ViolationStore,
) -> None:
    made = await violations.upsert_observed(KEY, content_observation(1), now=T0)
    vid = made.stored.violation.violation_id.root
    exception_id = new_uuid()
    await violations.set_exception(CUSTOMER, DOMAIN, vid, exception_id, if_match=made.stored.etag)

    result = await _resolve(violations, vid)

    assert result.outcome == "resolved"
    assert result.was_excepted
    assert result.stored.violation.status == "resolved"
    held = result.stored.violation.exception_id
    assert held is not None and held.root == exception_id


async def test_a_violation_outside_the_fix_scope_is_refused(violations: ViolationStore) -> None:
    made = await violations.upsert_observed(KEY, content_observation(1), now=T0)
    vid = made.stored.violation.violation_id.root

    other_domain = await _resolve(violations, vid, domain_id=OTHER_DOMAIN)
    other_customer = await _resolve(violations, vid, customer_id="globex")
    other_cloud = await _resolve(violations, vid, cloud="government")
    missing = await _resolve(violations, new_uuid())

    assert other_domain.outcome == "not_found" and other_domain.stored is None
    assert other_customer.outcome == "not_found"
    assert other_cloud.outcome == "out_of_scope" and other_cloud.stored is None
    assert missing.outcome == "not_found"
    still = await violations.get(CUSTOMER, DOMAIN, vid)
    assert still is not None and still.violation.status == "open"


class _ConflictOnce(InMemoryDocumentBackend):
    """A concurrent writer bumps the record between the read and the replace, once."""

    def __init__(self) -> None:
        super().__init__()
        self.armed = False

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> dict[str, Any]:
        if self.armed:
            self.armed = False
            current = await self.read(
                str(document["customer_id"]), str(document["domain_id"]), str(document["id"])
            )
            assert current is not None
            current["occurrence_count"] = int(current["occurrence_count"]) + 1
            await super().replace(current, if_match=current["_etag"])
        return await super().replace(document, if_match=if_match)


async def test_a_concurrent_change_is_re_read_and_resolved_on_top() -> None:
    backend = _ConflictOnce()
    store = InMemoryViolationStore(backend)
    made = await store.upsert_observed(KEY, content_observation(1), now=T0)
    backend.armed = True

    result = await _resolve(store, made.stored.violation.violation_id.root)

    assert result.outcome == "resolved"
    assert result.stored.violation.occurrence_count == 2  # the concurrent bump survived


class _AlwaysConflict(InMemoryDocumentBackend):
    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> dict[str, Any]:
        raise DocumentConflictError


async def test_a_record_that_keeps_changing_is_stale_version() -> None:
    store = InMemoryViolationStore(_AlwaysConflict())
    made = await store.upsert_observed(KEY, content_observation(1), now=T0)

    with pytest.raises(GovernancePolicyStaleError) as info:
        await _resolve(store, made.stored.violation.violation_id.root)
    assert info.value.reason == "violation_modified"


# --- no reopen from pre-fix findings ------------------------------------------------------------


async def test_pre_fix_findings_seen_again_do_not_reopen(violations: ViolationStore) -> None:
    made = await violations.upsert_observed(KEY, content_observation(1, 2, 3), now=T0)
    fixed = await _resolve(violations, made.stored.violation.violation_id.root)

    # the next evaluator run still counts the same pre-suspension interactions (60 min window),
    # and later runs see a shrinking subset as old ones leave the window
    for later, seen in ((15, (1, 2, 3)), (30, (2, 3)), (45, (3,))):
        again = await violations.upsert_observed(
            KEY, content_observation(*seen), now=T0 + timedelta(minutes=later)
        )
        assert not again.created
        assert again.stored.violation.violation_id == fixed.stored.violation.violation_id
        assert again.stored.violation.status == "resolved"
    rows = await violations.get(CUSTOMER, DOMAIN, fixed.stored.violation.violation_id.root)
    assert rows is not None and rows.etag == fixed.stored.etag  # never written again


async def test_a_post_fix_finding_opens_a_new_violation(violations: ViolationStore) -> None:
    made = await violations.upsert_observed(KEY, content_observation(1, 2), now=T0)
    fixed = await _resolve(violations, made.stored.violation.violation_id.root)

    # interaction 9 happened after the fix (alongside pre-fix ones still in the window)
    fresh = await violations.upsert_observed(
        KEY, content_observation(2, 9), now=T0 + timedelta(minutes=20)
    )

    assert fresh.created
    assert fresh.stored.violation.status == "open"
    assert fresh.stored.violation.violation_id != fixed.stored.violation.violation_id
    # and once open, the next observation bumps it as usual
    bumped = await violations.upsert_observed(
        KEY, content_observation(1, 2), now=T0 + timedelta(minutes=25)
    )
    assert not bumped.created
    assert bumped.stored.violation.violation_id == fresh.stored.violation.violation_id


async def test_state_evidence_after_a_fix_reopens(violations: ViolationStore) -> None:
    made = await violations.upsert_observed(
        KEY, content_observation(1, kind="catalog_entity"), now=T0
    )
    await _resolve(violations, made.stored.violation.violation_id.root)

    again = await violations.upsert_observed(
        KEY, content_observation(1, kind="catalog_entity"), now=T0 + timedelta(minutes=5)
    )

    assert again.created  # a state condition that persists is a real breach


async def test_a_condition_cleared_resolution_still_reopens(violations: ViolationStore) -> None:
    run1 = new_uuid()
    obs = content_observation(1)
    made = await violations.upsert_observed(KEY, obs, now=T0)
    cleared = await violations.resolve_missing(
        CUSTOMER, [DOMAIN], run_id=run1, policy_id=POLICY, rule_id=RULE, now=T0
    )
    assert [c.violation.violation_id for c in cleared] == [made.stored.violation.violation_id]

    again = await violations.upsert_observed(KEY, content_observation(1), now=T0)

    assert again.created  # only a verified fix suppresses the repeat


async def test_other_keys_are_unaffected_by_a_fix(violations: ViolationStore) -> None:
    made = await violations.upsert_observed(KEY, content_observation(1), now=T0)
    await _resolve(violations, made.stored.violation.violation_id.root)
    other_key = dedup_key("support-governance", "pii-access", SUBJECT, "reads_sensitive")

    other = await violations.upsert_observed(other_key, observation(run_id=new_uuid()), now=T0)

    assert other.created
