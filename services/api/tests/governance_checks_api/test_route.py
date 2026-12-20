"""PRP-129 criteria 1, 3 and 6 over HTTP: the pass flow and its audit record, the no-oracle
answer, authorization denials and the switch-off behaviour."""

from __future__ import annotations

import json

import pytest
from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from neurosphere_api.governance.checks import configure_governance_checks
from neurosphere_core.governance.checks import RiskSystem

from .gov_check_support import (
    CI_APP,
    EXPIRED,
    GHOST,
    HASH_B,
    NO_ROLE,
    OPS_AGENT,
    OPS_V1,
    OPS_VIEWER,
    PATH,
    TRIAGE,
    TRIAGE_V2,
    WRONG_CLOUD,
    body,
    build,
)


def _codes(response) -> dict[str, tuple[str, str]]:  # type: ignore[no-untyped-def]
    return {c["check"]: (c["status"], c["reason_code"]) for c in response.json()["checks"]}


def test_registered_approved_version_passes_and_is_audited() -> None:
    w = build()
    w.risk.add(RiskSystem("claims", FINANCE, "registered"), [TRIAGE], tier="limited")
    response = w.post(CI_APP)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["result"] == "warn" and payload["exit_code"] == 0  # safety: unknown, reported
    codes = _codes(response)
    assert codes["registered"] == ("pass", "registered")
    assert codes["approved"] == ("pass", "approved")
    assert codes["policy_clean"] == ("pass", "no_open_violations")
    assert codes["risk_assessed"] == ("pass", "risk_recorded")
    assert codes["safety_evaluated"] == ("unknown", "safety_records_unavailable")
    assert len(payload["checks"]) == 5
    assert response.headers["cache-control"] == "no-store"
    records = [
        r for r in w.records("contoso.finance") if r.operation == "governance.registration_check"
    ]
    assert len(records) == 1
    record = records[0]
    assert f"check={payload['check_id']}" in (record.outcome.detail or "")
    assert record.subject.target.canonical_id == TRIAGE_V2
    assert record.actor is not None
    dumped = record.model_dump_json()
    assert "Bearer" not in dumped and "eyJ" not in dumped


def test_all_required_checks_passing_is_pass_zero() -> None:
    from neurosphere_core.governance.checks import CheckSettings

    w = build(settings=CheckSettings(fail_on=frozenset({"registered", "approved"})))
    w.risk.add(RiskSystem("claims", FINANCE, "registered"), [TRIAGE], tier="limited")
    w.plane.checker._safety = _AlwaysEvaluated()  # type: ignore[attr-defined]
    payload = w.post(CI_APP).json()
    assert (payload["result"], payload["exit_code"]) == ("pass", 0)


class _AlwaysEvaluated:
    async def evaluated(self, scope: object, version: object) -> bool:
        return True


def test_a_failing_required_check_is_fail_one() -> None:
    w = build()
    w.violations.by_subject[TRIAGE] = ["critical"]
    payload = w.post(CI_APP).json()
    assert (payload["result"], payload["exit_code"]) == ("fail", 1)
    assert _codes_of(payload)["policy_clean"] == ("fail", "open_violations")


def _codes_of(payload: dict) -> dict[str, tuple[str, str]]:
    return {c["check"]: (c["status"], c["reason_code"]) for c in payload["checks"]}


def test_config_hash_mismatch_fails() -> None:
    w = build()
    payload = w.post(CI_APP, body(config_hash=HASH_B)).json()
    assert _codes_of(payload)["registered"] == ("fail", "config_hash_mismatch")
    assert payload["exit_code"] == 1


def _stable(response) -> dict:  # type: ignore[no-untyped-def]
    payload = response.json()
    payload.pop("check_id")
    payload.pop("decided_at")
    return payload


def test_missing_and_foreign_ids_get_the_same_answer() -> None:
    w = build()
    missing = w.post(CI_APP, body(agent_version_id=GHOST))
    foreign = w.post(CI_APP, body(agent_version_id=OPS_V1))
    foreign_agent = w.post(CI_APP, body(agent_version_id=None, agent_id=OPS_AGENT))
    other_customer = w.post(
        CI_APP, body(agent_version_id="commercial:fabrikam:foundry:agent_version:triage-bot/v2")
    )
    cross_cloud = w.post(
        CI_APP, body(agent_version_id="government:contoso:foundry:agent_version:triage-bot/v2")
    )
    assert missing.status_code == 200
    expected = _stable(missing)
    for other in (foreign, foreign_agent, other_customer, cross_cloud):
        assert other.status_code == 200
        assert _stable(other) == expected
    assert _codes(missing)["registered"] == ("fail", "not_registered")
    assert all(c["evidence_ref"] is None for c in missing.json()["checks"])
    text = foreign.text
    assert "ops-bot" not in text and "Agent ops-bot" not in text


def test_a_viewer_of_another_domain_sees_this_version_as_missing() -> None:
    w = build()
    seen = w.world.h.client.post(PATH, json=body(), headers=w.world.h.auth(OPS_VIEWER))
    assert seen.status_code == 200
    assert _codes(seen)["registered"] == ("fail", "not_registered")


@pytest.mark.parametrize("who", [NO_ROLE, WRONG_CLOUD, EXPIRED])
def test_callers_without_the_permission_get_403_and_a_denial(who: str) -> None:
    w = build()
    if who == EXPIRED:
        w.world.h.clock.advance(5)
    response = w.world.h.client.post(PATH, json=body(), headers=w.world.h.auth(who))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert [(a.permission, a.reason) for a in w.denials.attempts] == [
        ("registration.check", "permission_missing")
    ]


def test_auditor_without_registration_check_is_denied_and_recorded() -> None:
    from ui_adapters_api.adapter_support import AUDITOR  # pyright: ignore[reportMissingImports]

    w = build()
    response = w.world.h.client.post(PATH, json=body(), headers=w.world.h.auth(AUDITOR))
    assert response.status_code == 403
    assert [a.permission for a in w.denials.attempts] == ["registration.check"]
    assert w.denials.attempts[0].reason == "permission_missing"


def test_unauthenticated_is_401() -> None:
    w = build()
    assert w.client.post(PATH, json=body()).status_code == 401


def test_switched_off_route_answers_404() -> None:
    w = build()
    configure_governance_checks(w.world.h.app, None)
    response = w.post(CI_APP)
    assert response.status_code == 404
    assert response.json()["reason"] == "not_found"
    assert response.json()["detail"] == "No such route."


def test_response_is_a_contract_document() -> None:
    from neurosphere_contracts.policy.v1.registration_check_response import (
        RegistrationCheckResponse,
    )

    w = build()
    RegistrationCheckResponse.model_validate(w.post(CI_APP).json())


def test_agent_with_semver_resolves_the_version() -> None:
    w = build()
    payload = w.post(
        CI_APP, body(agent_version_id=None, agent_id=TRIAGE, semver="2.0.0", config_hash=None)
    ).json()
    assert _codes_of(payload)["registered"] == ("pass", "registered")


def test_run_ref_with_slashes_is_hashed_in_the_detail() -> None:
    w = build()
    w.post(CI_APP)
    record = next(
        r for r in w.records("contoso.finance") if r.operation == "governance.registration_check"
    )
    assert "contoso/triage-bot" not in (record.outcome.detail or "")
    assert ":ref=h-" in (record.outcome.detail or "")
    assert json.dumps(record.model_dump(mode="json")).count("runs/42") == 0
