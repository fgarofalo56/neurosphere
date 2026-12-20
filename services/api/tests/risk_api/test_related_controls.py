"""Related controls for a registered system (PRP-128 item 6)."""

from __future__ import annotations

import re

import pytest
from authz.authz_helpers import principal_id_for  # pyright: ignore[reportMissingImports]
from neurosphere_core.compliance import scan_for_claims
from neurosphere_core.compliance.tier_map import STATEMENT

from risk_api.risk_api_support import (  # pyright: ignore[reportMissingImports]
    ADMIN,
    AUDITOR,
    NOBODY,
    OUTSIDER,
    VIEWER,
    RiskWorld,
    answers,
    build,
    systems,
)

PATH = f"{systems()}/claims/related-controls"
OBLIGATION = re.compile(r"\b(required|requires|applies)\b", re.IGNORECASE)


@pytest.fixture
def rw() -> RiskWorld:
    world = build()
    assert world.create().status_code == 201
    return world


def _record(rw: RiskWorld, tier: str, framework: str | None = None) -> None:
    etag = rw.get(ADMIN, f"{systems()}/claims").headers["ETag"]
    body: dict[str, object] = {"tier": tier, "answers": answers()}
    if framework is not None:
        body["framework"] = framework
    made = rw.post(ADMIN, f"{systems()}/claims/determinations", body, etag=etag)
    assert made.status_code == 201, made.text


def test_no_tier_recorded_is_an_empty_list_with_a_reason(rw: RiskWorld) -> None:
    response = rw.get(VIEWER, PATH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reason"] == "no_tier_recorded"
    assert body["controls"] == [] and body["tier"] is None
    assert body["statement"] == STATEMENT


def test_a_recorded_high_tier_lists_ids_and_labels(rw: RiskWorld) -> None:
    _record(rw, "high", "eu_ai_act")
    response = rw.get(AUDITOR, PATH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tier"] == "high" and body["framework"] == "eu_ai_act"
    assert body["determined_by"] == principal_id_for(ADMIN)
    ids = [c["control_id"] for c in body["controls"]]
    assert "eu-ai-act.art-9" in ids and "eu-ai-act.art-27" in ids
    assert all(c["label"] and c["framework_id"] == "eu_ai_act" for c in body["controls"])
    assert body["reason"] is None
    assert not OBLIGATION.search(response.text)
    assert scan_for_claims(response.text) == []


def test_the_own_questionnaire_reads_every_table_with_a_row(rw: RiskWorld) -> None:
    _record(rw, "prohibited")
    body = rw.get(VIEWER, PATH).json()
    assert body["framework"] == "internal"
    assert [c["control_id"] for c in body["controls"]] == ["eu-ai-act.art-5"]


@pytest.mark.parametrize(
    ("tier", "framework", "reason"),
    [
        ("limited", "eu_ai_act", "no_row_for_tier"),
        ("minimal", None, "no_row_for_tier"),
        ("high", "nist_ai_rmf", "no_table_for_framework"),
        ("high", "iso_42001", "no_table_for_framework"),
    ],
)
def test_a_tier_or_framework_with_no_row_is_empty(
    rw: RiskWorld, tier: str, framework: str | None, reason: str
) -> None:
    _record(rw, tier, framework)
    body = rw.get(VIEWER, PATH).json()
    assert body["tier"] == tier and body["controls"] == [] and body["reason"] == reason
    assert not OBLIGATION.search(str(body))


def test_a_foreign_system_id_is_404_with_a_recorded_denial(rw: RiskWorld) -> None:
    response = rw.get(VIEWER, f"{systems()}/not-ours/related-controls")
    assert response.status_code == 404
    denied = [r for r in rw.records() if r.kind == "denied"]
    assert denied and denied[-1].denial is not None
    assert denied[-1].denial.reason == "ai_system_not_found"


def test_outside_the_scope_or_without_a_role_is_refused(rw: RiskWorld) -> None:
    assert rw.get(OUTSIDER, PATH).status_code == 403
    assert rw.get(NOBODY, PATH).status_code == 403
    assert rw.get(None, PATH).status_code == 401


def test_an_allowed_read_is_audited_by_count(rw: RiskWorld) -> None:
    _record(rw, "high", "eu_ai_act")
    assert rw.get(VIEWER, PATH).status_code == 200
    reads = [r for r in rw.records() if r.operation == "risk.related_controls"]
    assert reads and reads[-1].outcome is not None
    assert reads[-1].outcome.detail == "decision=allow"
