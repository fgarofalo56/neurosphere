"""Violation source (PRP-132 AC1/AC3 at unit level): scope, window, ids only."""

from __future__ import annotations

from datetime import timedelta

from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.policy.v1.policy_violation import PolicyViolationEvidence
from neurosphere_core.governance.policy.ids import dedup_key
from neurosphere_core.governance.policy.memory_store import InMemoryViolationStore
from neurosphere_core.governance.policy.store import ViolationObservation
from neurosphere_core.incidents.sources import ViolationSource

from .incident_world import AGENT_A, DOMAIN_A, DOMAIN_B, NOW, make_rule


def _observation(
    subject: str, *, domain: str = DOMAIN_A, severity: str = "high", policy: str = "pii"
) -> ViolationObservation:
    return ViolationObservation(
        cloud="commercial",
        customer_id="acme",
        domain_id=domain,
        policy_id=policy,
        policy_version=1,
        rule_id="r",
        rule_kind="data_sensitivity_access",
        severity=severity,  # type: ignore[arg-type]
        subject=TargetRef(canonical_id=subject, entity_type="agent"),
        evidence_class="reads_sensitive",
        evidence=(
            PolicyViolationEvidence.model_validate(
                {
                    "evidence_kind": "relation",
                    "ref": subject + "/reads",
                    "observed_at": "2026-11-20T09:00:00Z",
                }
            ),
        ),
        run_id="run-1",
        correlation_id="corr-test",
    )


async def _put(store: InMemoryViolationStore, o: ViolationObservation) -> None:
    key = dedup_key(o.policy_id, o.rule_id, o.subject.canonical_id, o.evidence_class)
    await store.upsert_observed(key, o, now=NOW)


async def test_open_violations_in_the_rule_domain_become_id_only_signals() -> None:
    store = InMemoryViolationStore()
    await _put(store, _observation(AGENT_A))
    await _put(store, _observation("commercial:acme:foundry:agent:other", domain=DOMAIN_B))
    await _put(store, _observation("commercial:acme:foundry:agent:low", severity="low"))
    read = await ViolationSource(store).read(make_rule(), NOW + timedelta(minutes=1), {})
    assert [s.subject_id for s in read.signals] == [AGENT_A]
    signal = read.signals[0]
    assert signal.domain_id == DOMAIN_A
    assert signal.evidence[0][0] == "policy_violation"
    assert signal.dedup_key.startswith("violation:")
    assert "reads" not in repr(signal)


async def test_policy_filter_and_window_narrow_the_signals() -> None:
    store = InMemoryViolationStore()
    await _put(store, _observation(AGENT_A, policy="pii"))
    rule = make_rule(
        conditions={
            "min_severity": "low",
            "count_threshold": 1,
            "window_minutes": 10,
            "policy_ids": ["other"],
        }
    )
    assert (await ViolationSource(store).read(rule, NOW, {})).signals == []
    late = make_rule(conditions={"min_severity": "low", "count_threshold": 1, "window_minutes": 10})
    assert (await ViolationSource(store).read(late, NOW + timedelta(hours=1), {})).signals == []
