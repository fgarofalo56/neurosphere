"""The plane adapters (PRP-129 item 4) against the real PRP-105 violation store and the real
PRP-127 risk register reader: field names, open-only filtering, excepted violations, scope."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    OPERATIONS,
)
from neurosphere_api.governance.checks.readers import (
    PolicyApprovalReader,
    PolicyViolationReader,
    RiskRegisterAdapter,
)
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.policy.v1.policy_violation import PolicyViolationEvidence
from neurosphere_core.governance.checks import PlaneUnavailableError
from neurosphere_core.governance.policy import (
    InMemoryViolationStore,
    ViolationObservation,
    dedup_key,
)
from risk_api.risk_api_support import (  # pyright: ignore[reportMissingImports]
    FIN_AGENT,
    OUTSIDER,
    STEWARD,
)
from risk_api.risk_api_support import build as risk_build  # pyright: ignore[reportMissingImports]

from .gov_check_support import CI_APP, TRIAGE, TRIAGE_V2, build

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _observation(subject: str, severity: str, domain: str = FINANCE) -> ViolationObservation:
    return ViolationObservation(
        cloud="commercial",
        customer_id=CUSTOMER,
        domain_id=domain,
        policy_id="support-governance",
        policy_version=1,
        rule_id="r-" + severity,
        rule_kind="residency",
        severity=severity,  # type: ignore[arg-type]
        subject=TargetRef(canonical_id=subject, entity_type="agent"),
        evidence_class="test",
        evidence=(
            PolicyViolationEvidence.model_validate(
                {
                    "evidence_kind": "catalog_entity",
                    "ref": subject,
                    "observed_at": "2026-12-01T10:00:00Z",
                }
            ),
        ),
        run_id="run-1",
        correlation_id="corr-test",
    )


def _key(obs: ViolationObservation) -> str:
    return dedup_key(obs.policy_id, obs.rule_id, obs.subject.canonical_id, obs.evidence_class)


def test_open_violations_reads_open_only_and_skips_excepted() -> None:
    w = build()
    store = InMemoryViolationStore()

    async def seed() -> None:
        high = _observation(TRIAGE, "high")
        await store.upsert_observed(_key(high), high, now=NOW)
        critical = _observation(TRIAGE, "critical")
        excepted = await store.upsert_observed(_key(critical), critical, now=NOW)
        await store.set_exception(
            CUSTOMER,
            FINANCE,
            excepted.stored.violation.violation_id.root,
            str(uuid.uuid4()),
            if_match=excepted.stored.etag,
        )
        elsewhere = _observation(TRIAGE, "low", OPERATIONS)
        await store.upsert_observed(_key(elsewhere), elsewhere, now=NOW)

    asyncio.run(seed())
    app = SimpleNamespace(
        state=SimpleNamespace(governance_policy=SimpleNamespace(violations=store))
    )
    reader = PolicyViolationReader(app)
    scope = asyncio.run(w.world.scope_of(CI_APP))
    found = asyncio.run(reader.open_violations(scope, FINANCE, (TRIAGE_V2, TRIAGE)))
    assert found.severities == ("high",)
    assert not found.truncated


def test_absent_planes_raise_unavailable() -> None:
    app = SimpleNamespace(state=SimpleNamespace())
    w = build()
    scope = asyncio.run(w.world.scope_of(CI_APP))
    for call in (
        PolicyViolationReader(app).open_violations(scope, FINANCE, (TRIAGE,)),
        RiskRegisterAdapter(app).systems_containing(scope, (TRIAGE,)),
    ):
        try:
            asyncio.run(call)
        except PlaneUnavailableError:
            continue
        raise AssertionError("expected PlaneUnavailableError")


def test_risk_adapter_reads_ids_state_tier_and_assessment_only() -> None:
    rw = risk_build()
    created = rw.create(STEWARD, member_ids=[FIN_AGENT])
    assert created.status_code in (200, 201), created.text
    app: Any = rw.world.h.app
    adapter = RiskRegisterAdapter(app)
    scope = rw.scope(STEWARD)
    systems = asyncio.run(adapter.systems_containing(scope, (TRIAGE_V2, FIN_AGENT)))
    assert [(s.ai_system_id, s.domain_id) for s in systems] == [("claims", FINANCE)]
    assert asyncio.run(adapter.latest_tier(scope, FINANCE, "claims")) is None
    assert asyncio.run(adapter.assessment_approved(scope, FINANCE, "claims")) is False


def _approval_app(statuses: dict[str, str]) -> Any:
    class Runner:
        def __init__(self, decider: object) -> None:
            self.decider = decider

        async def run(self, scope: object, version: object, *, now: datetime) -> Any:
            return SimpleNamespace(
                results=[SimpleNamespace(check_id=k, status=v) for k, v in statuses.items()]
            )

    return SimpleNamespace(
        state=SimpleNamespace(
            governance_policy=SimpleNamespace(decider=object()),
            catalog_registration_factory=Runner,
        )
    )


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ({"registration_required_approval": "failed"}, "required"),
        ({"registration_required_approval": "warning"}, "not_required"),
        ({"registration_required_approval": "passed"}, "not_required"),
        (
            {"registration_required_approval": "failed", "registration_snapshot": "unknown"},
            "unknown",
        ),
    ],
)
def test_approval_reader_maps_prp108_results(statuses: dict[str, str], expected: str) -> None:
    reader = PolicyApprovalReader(_approval_app(statuses))
    result = asyncio.run(reader.approval_requirement(object(), object(), now=NOW))  # type: ignore[arg-type]
    assert result == expected


def test_approval_reader_without_a_plane_is_unavailable() -> None:
    reader = PolicyApprovalReader(SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(PlaneUnavailableError):
        asyncio.run(reader.approval_requirement(object(), object(), now=NOW))  # type: ignore[arg-type]


def test_risk_adapter_hides_systems_outside_the_callers_domains() -> None:
    rw = risk_build()
    assert rw.create(STEWARD, member_ids=[FIN_AGENT]).status_code in (200, 201)
    adapter = RiskRegisterAdapter(rw.world.h.app)
    scope = rw.scope(OUTSIDER)  # steward of OPERATIONS only
    assert asyncio.run(adapter.systems_containing(scope, (FIN_AGENT,))) == ()
