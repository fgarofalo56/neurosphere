"""PRP-83 item 1: residency enforcement on domain creation and the residency report route."""

from __future__ import annotations

import json
from typing import Any

import pytest
from platform_harness import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    BASE,
    CUSTOMER_ADMIN,
    DOMAIN_ADMIN,
    EXPIRED_ADMIN,
    FINANCE,
    PlatformWorld,
    configure_env,
    domain_body,
)


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)


def _world(monkeypatch: pytest.MonkeyPatch, approved: str | None) -> PlatformWorld:
    if approved is not None:
        monkeypatch.setenv("NS_RESIDENCY_APPROVED_REGIONS", approved)
    return PlatformWorld.build()


def _create(world: PlatformWorld, **over: Any) -> Any:
    return world.composed.client().post(
        f"{BASE}/domains", json=domain_body(**over), headers=world.auth(CUSTOMER_ADMIN)
    )


def test_region_outside_the_set_is_422_with_reason_stores_nothing_and_audits_the_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch, "eastus2,westus3")
    response = _create(world, residency_region="centralus")
    assert response.status_code == 422, response.text
    assert "residency_region_not_approved" in response.text
    assert world.repository._docs == {}  # pyright: ignore[reportPrivateUsage]
    dump = json.dumps(world.records())
    assert "residency_region_not_approved" in dump and "finance" in dump
    for leaked in ("centralus", "westus3"):
        assert leaked not in dump and leaked not in response.text


def test_government_region_on_a_commercial_deployment_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch, "eastus2,usgovvirginia")
    response = _create(world, residency_region="usgovvirginia")
    assert response.status_code == 422
    assert "residency_region_wrong_cloud" in response.text


def test_an_approved_region_is_created(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch, "eastus2")
    assert _create(world).status_code == 201


def test_unset_policy_is_today_and_the_report_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch, None)
    assert _create(world, residency_region="centralus").status_code == 201
    body = (
        world.composed.client().get(f"{BASE}/residency", headers=world.auth(CUSTOMER_ADMIN)).json()
    )
    assert body["policy"] == "unset" and body["approved_regions"] == []
    assert {d["within_policy"] for d in body["domains"]} == {"unknown"}
    assert body["content_store"] is None


def test_report_marks_domains_inside_and_outside(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch, None)
    assert _create(world, residency_region="centralus").status_code == 201
    # a stricter policy applied later never changes stored domains, it only reports them
    strict = _world(monkeypatch, "eastus2")
    strict.repository._docs.update(world.repository._docs)  # pyright: ignore[reportPrivateUsage]
    before = dict(strict.repository._docs)  # pyright: ignore[reportPrivateUsage]
    body = (
        strict.composed.client()
        .get(f"{BASE}/residency", headers=strict.auth(CUSTOMER_ADMIN))
        .json()
    )
    assert body["policy"] == "enforced" and body["approved_regions"] == ["eastus2"]
    by_id = {d["domain_id"]: d["within_policy"] for d in body["domains"]}
    assert by_id[FINANCE] == "false"
    assert strict.repository._docs == before  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize("who", [DOMAIN_ADMIN, ANALYST, EXPIRED_ADMIN])
def test_report_needs_customer_level_config_manage(
    monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    world = _world(monkeypatch, "eastus2")
    assert _create(world).status_code == 201
    response = world.composed.client().get(f"{BASE}/residency", headers=world.auth(who))
    assert response.status_code == 403
    assert FINANCE not in response.text and "eastus2" not in response.text


def test_report_without_a_token_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch, None)
    assert world.composed.client().get(f"{BASE}/residency").status_code == 401
