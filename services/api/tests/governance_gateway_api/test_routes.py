"""PRP-112 item 5: list, read and draft routes (criteria 1, 2, 4 and 10 at the route level)."""

from __future__ import annotations

from typing import Any

import pytest
from govgateway_api_harness import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    FINANCE,
    GATEWAY_ID,
    GRANT_1,
    GRANT_2,
    STEWARD,
    GatewayWorld,
)
from govpolicy_api_harness import VIEWER  # pyright: ignore[reportMissingImports]
from neurosphere_core.governance.enforcement.gateway import parse_apply_diff

KEY_1 = "idem-gov-gateway-000001"
KEY_2 = "idem-gov-gateway-000002"


def _problem(response: Any) -> dict[str, Any]:
    assert response.headers["content-type"].startswith("application/problem+json"), response.text
    return response.json()


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> GatewayWorld:
    return GatewayWorld.build(monkeypatch)


def test_list_shows_every_point_with_its_capability_statement(world: GatewayWorld) -> None:
    response = world.call("GET", VIEWER, world.bindings_path())
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    points = {i["binding"]["point"] for i in items}
    assert points == {"gateway", "sdk"}  # model_allow_list binds both
    for item in items:
        assert item["capability"]["what_it_blocks"]
        assert item["binding"]["mode"] == "audit"
    gateway = next(i for i in items if i["binding"]["point"] == "gateway")
    assert [g["gateway_id"] for g in gateway["gateways"]] == [GATEWAY_ID]
    assert "in-memory gateway twin only" in gateway["note"]
    assert gateway["advisory"] is None


def test_read_one_binding_and_unknown_is_404(world: GatewayWorld) -> None:
    binding_id = world.gateway_binding().binding.binding_id.root
    one = world.call("GET", VIEWER, f"{world.bindings_path()}/{binding_id}")
    assert one.status_code == 200, one.text
    assert one.json()["binding"]["binding_id"] == binding_id
    missing = world.call("GET", VIEWER, f"{world.bindings_path()}/b-{'0' * 32}")
    assert missing.status_code == 404


def test_audit_binding_never_drafts_and_the_gateway_is_untouched(world: GatewayWorld) -> None:
    world.publish_grant(GRANT_1)
    world.apim.calls.clear()
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.apply(STEWARD, binding_id, key=KEY_1)
    assert response.status_code == 422, response.text
    assert _problem(response)["reason"] == "binding_not_enforce"
    assert world.apim.writes() == []
    page = world.run(world.gov.intents.list("contoso", FINANCE))
    assert page.items == ()  # no intent was drafted


def test_enforce_drafts_a_canary_with_the_connector_plan(world: GatewayWorld) -> None:
    world.publish_grant(GRANT_1)
    world.publish_grant(GRANT_2)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    world.apim.calls.clear()

    response = world.apply(STEWARD, binding_id, key=KEY_1)
    assert response.status_code == 201, response.text
    view = response.json()
    intent = view["intent"]
    assert intent["action_kind"] == "gateway_policy_apply"
    assert intent["target"]["entity_type"] == "enforcement_binding"
    assert intent["target"]["canonical_id"].endswith(binding_id)
    ops = intent["proposed_diff"]["operations"]
    assert ops[0]["op"] == "test" and ops[0]["path"] == "/plan_digest"
    plan = parse_apply_diff(_diff(intent))
    assert plan.rollout == "canary" and len(plan.products) == 1
    assert plan.allowed_deployments == ("chat-prod",)
    assert view["requires_approval"] is True
    assert view["self_approval_forbidden"] is True
    assert view["advisory"] is False
    assert world.apim.writes() == []  # the API only dry-runs

    replay = world.apply(STEWARD, binding_id, key=KEY_1)
    assert replay.status_code == 200
    assert replay.json()["intent"]["intent_id"] == intent["intent_id"]


def test_all_needs_a_verified_canary_first(world: GatewayWorld) -> None:
    world.publish_grant(GRANT_1)
    world.publish_grant(GRANT_2)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.apply(STEWARD, binding_id, rollout="all", key=KEY_1)
    assert response.status_code == 422
    assert _problem(response)["reason"] == "canary_required"

    canary = world.apply(STEWARD, binding_id, key=KEY_1).json()["intent"]
    world.execute(canary["intent_id"])
    widened = world.apply(STEWARD, binding_id, rollout="all", key=KEY_2)
    assert widened.status_code == 201, widened.text
    plan = parse_apply_diff(_diff(widened.json()["intent"]))
    assert plan.rollout == "all"
    assert {p.grant_id for p in plan.products} == {GRANT_1, GRANT_2}
    assert len(plan.records) == 1


def test_no_owned_product_is_refused(world: GatewayWorld) -> None:
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.apply(STEWARD, binding_id, key=KEY_1)
    assert response.status_code == 422
    assert _problem(response)["reason"] == "no_owned_products"


def test_a_gateway_of_another_domain_or_unknown_is_404(world: GatewayWorld) -> None:
    world.publish_grant(GRANT_1)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.apply(STEWARD, binding_id, key=KEY_1, gateway_id="gw-" + "a" * 32)
    assert response.status_code == 404


def test_drafting_needs_action_propose(world: GatewayWorld) -> None:
    world.publish_grant(GRANT_1)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    assert world.apply(VIEWER, binding_id, key=KEY_1).status_code == 403
    assert world.apply(None, binding_id, key=KEY_1).status_code == 401
    assert world.apply(ANALYST, binding_id, key=KEY_1).status_code in (201, 200)


def test_other_domain_path_is_denied(world: GatewayWorld) -> None:
    other = FINANCE.replace("finance", "operations")
    assert world.call("GET", VIEWER, world.bindings_path(other)).status_code == 403


def _diff(intent: dict[str, Any]) -> Any:
    from neurosphere_contracts.actions.v1.action_intent import ProposedDiff

    return ProposedDiff.model_validate(intent["proposed_diff"])
