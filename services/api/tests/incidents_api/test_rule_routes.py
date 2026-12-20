"""PRP-132 item 4: alert-rule routes (AC6): customer-level config.manage, validation, versions."""

from __future__ import annotations

from typing import Any

import pytest
from authz.authz_helpers import OPERATIONS  # pyright: ignore[reportMissingImports]
from neurosphere_core.auth.scope import customer_control_domain_id
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.incidents import build_rule

from .incidents_api_support import (
    ADMIN,
    CUSTOMER_ADMIN,
    RULES,
    STEWARD,
    IncidentWorld,
    build,
    rule_body,
)


@pytest.fixture
def world() -> IncidentWorld:
    return build()


def _create(world: IncidentWorld, rule_id: str = "violations", **patch: Any) -> Any:
    return world.post(CUSTOMER_ADMIN, RULES, {"alert_rule_id": rule_id, **rule_body(**patch)})


def test_customer_admin_creates_reads_updates_and_disables(world: IncidentWorld) -> None:
    created = _create(world)
    assert created.status_code == 201, created.text
    assert created.json()["version"] == 1
    etag = created.headers["ETag"]
    listed = world.get(CUSTOMER_ADMIN, RULES)
    assert [r["alert_rule_id"] for r in listed.json()["items"]] == ["violations"]
    missing = world.put(CUSTOMER_ADMIN, f"{RULES}/violations", rule_body(severity="critical"))
    assert missing.status_code == 422
    updated = world.put(
        CUSTOMER_ADMIN, f"{RULES}/violations", rule_body(severity="critical"), etag=etag
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2 and updated.json()["severity"] == "critical"
    stale = world.put(CUSTOMER_ADMIN, f"{RULES}/violations", rule_body(), etag=etag)
    assert stale.status_code == 409
    moved = world.put(
        CUSTOMER_ADMIN,
        f"{RULES}/violations",
        rule_body(domain=OPERATIONS),
        etag=updated.headers["ETag"],
    )
    assert moved.status_code == 422
    disabled = world.post(
        CUSTOMER_ADMIN, f"{RULES}/violations/disable", etag=updated.headers["ETag"]
    )
    assert disabled.status_code == 200 and disabled.json()["enabled"] is False
    assert world.get(CUSTOMER_ADMIN, f"{RULES}/violations").json()["enabled"] is False
    ops = [r.operation for r in world.records() if r.outcome != "denied"]
    for op in ("alert_rule.create", "alert_rule.update", "alert_rule.disable"):
        assert op in ops
    assert _create(world).status_code == 409  # the id stays taken (disabled, not deleted)


@pytest.mark.parametrize("who", [STEWARD, ADMIN])
def test_domain_level_holders_cannot_manage_rules(world: IncidentWorld, who: str) -> None:
    assert world.get(who, RULES).status_code == 403
    denied = world.post(who, RULES, {"alert_rule_id": "x", **rule_body()})
    assert denied.status_code == 403
    assert denied.json()["reason"] in {"customer_scope_required", "permission_missing"}


@pytest.mark.parametrize(
    ("patch", "reason"),
    [
        ({"source": "telemetry"}, "alert_rule_source_unknown"),
        ({"source": "capture_failure"}, "alert_rule_source_not_supported"),
        ({"cooldown_minutes": 0}, "alert_rule_cooldown_too_short"),
        (
            {"conditions": {"min_severity": "low", "count_threshold": 5000, "window_minutes": 5}},
            "alert_rule_invalid",
        ),
        (
            {"domain": "commercial:fabrikam:catalog:domain:finance"},
            "alert_rule_scope_outside_customer",
        ),
    ],
)
def test_invalid_rules_are_422(world: IncidentWorld, patch: dict[str, Any], reason: str) -> None:
    response = _create(world, **patch)
    assert response.status_code == 422, response.text
    assert response.json()["reason"] == reason


def test_more_than_200_rules_is_422(world: IncidentWorld) -> None:
    import asyncio

    async def fill() -> None:
        for n in range(200):
            await world.stores.rules.create(
                build_rule(
                    rule_body(),
                    alert_rule_id=f"r{n}",
                    version=1,
                    cloud="commercial",
                    customer_id="contoso",
                )
            )

    asyncio.run(fill())
    response = _create(world, "one-too-many")
    assert response.status_code == 422
    assert response.json()["reason"] == "alert_rule_limit_reached"


def test_a_claim_left_by_a_failed_create_does_not_burn_the_id(
    world: IncidentWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs = world.stores.rules.documents
    original = docs.create
    failed: list[str] = []

    async def fail_rule_once(document: Any) -> Any:
        if document.get("doc_type") == "alert_rule" and not failed:
            failed.append(document["id"])
            raise DependencyTransientError("cosmos unavailable", reason="dependency_unavailable")
        return await original(document)

    monkeypatch.setattr(docs, "create", fail_rule_once)
    first = _create(world)
    assert first.status_code >= 500 and failed == ["violations"]
    # The orphan claim neither blocks the retry nor counts as a rule.
    assert world.get(CUSTOMER_ADMIN, f"{RULES}/violations").status_code == 404
    retried = _create(world)
    assert retried.status_code == 201, retried.text
    again = _create(world)
    assert again.status_code == 409 and again.json()["reason"] == "alert_rule_exists"


def test_a_claim_in_another_domain_still_conflicts(world: IncidentWorld) -> None:
    import asyncio

    control = customer_control_domain_id("commercial", "contoso")
    asyncio.run(world.stores.rules.claim("contoso", control, "violations", OPERATIONS))
    response = _create(world)
    assert response.status_code == 409
    assert response.json()["reason"] == "alert_rule_exists"
