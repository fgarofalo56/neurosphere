"""Scope filtering of the register routes (PRP-127 criterion 6)."""

from __future__ import annotations

import pytest
from authz.authz_helpers import OPERATIONS  # pyright: ignore[reportMissingImports]

from risk_api.risk_api_support import (  # pyright: ignore[reportMissingImports]
    AUDITOR,
    OUTSIDER,
    STEWARD,
    VIEWER,
    RiskWorld,
    answers,
    build,
    systems,
)


@pytest.fixture
def rw() -> RiskWorld:
    world = build()
    assert world.create().status_code == 201
    return world


def test_a_domain_outside_the_scope_is_refused(rw: RiskWorld) -> None:
    assert rw.get(OUTSIDER, systems()).status_code == 403
    assert rw.get(OUTSIDER, f"{systems()}/claims").status_code == 403


def test_the_other_domains_list_does_not_show_this_system(rw: RiskWorld) -> None:
    response = rw.get(OUTSIDER, systems(OPERATIONS))
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_a_foreign_id_is_404_with_a_recorded_denial(rw: RiskWorld) -> None:
    response = rw.get(VIEWER, f"{systems()}/not-ours")
    assert response.status_code == 404
    denied = [r for r in rw.records() if r.kind == "denied"]
    assert denied and denied[-1].denial is not None
    assert denied[-1].denial.reason == "ai_system_not_found"


def test_readers_cannot_manage(rw: RiskWorld) -> None:
    etag = rw.get(STEWARD, f"{systems()}/claims").headers["ETag"]
    for who in (VIEWER, AUDITOR):
        assert rw.post(who, f"{systems()}/claims/register", etag=etag).status_code == 403
        body = {"tier": "high", "answers": answers()}
        response = rw.post(who, f"{systems()}/claims/determinations", body, etag=etag)
        assert response.status_code == 403


def test_the_auditor_reads_the_register(rw: RiskWorld) -> None:
    response = rw.get(AUDITOR, systems())
    assert response.status_code == 200
    assert [s["ai_system_id"] for s in response.json()["items"]] == ["claims"]
