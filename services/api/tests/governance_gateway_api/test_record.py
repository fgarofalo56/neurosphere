"""PRP-112 item 5: ``record``, ``check`` and stage ``remove`` (criteria 6 and 7, route level)."""

from __future__ import annotations

from typing import Any

import pytest
from govgateway_api_harness import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    GRANT_1,
    STEWARD,
    GatewayWorld,
)
from neurosphere_connector_apim_gateway import gov_fragment_id
from neurosphere_connector_apim_gateway.compare import normalize_xml
from neurosphere_connector_apim_gateway.enforcement import gov_fragment_path
from neurosphere_connector_apim_gateway.grants import publication_names

KEY_1 = "idem-gov-record-0000001"
KEY_2 = "idem-gov-record-0000002"
P1 = publication_names(GRANT_1).product_policy


def _problem(response: Any) -> dict[str, Any]:
    assert response.headers["content-type"].startswith("application/problem+json"), response.text
    return response.json()


def _enforced(world: GatewayWorld) -> tuple[str, str]:
    """Grant published, binding in enforce, canary drafted and executed: (binding, intent)."""
    world.publish_grant(GRANT_1)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    drafted = world.apply(STEWARD, binding_id, key=KEY_1)
    assert drafted.status_code == 201, drafted.text
    intent_id = drafted.json()["intent"]["intent_id"]
    world.execute(intent_id)
    return binding_id, intent_id


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> GatewayWorld:
    return GatewayWorld.build(monkeypatch)


def test_record_a_verified_apply_sets_applied_and_never_mode(world: GatewayWorld) -> None:
    binding_id, intent_id = _enforced(world)
    response = world.record(STEWARD, binding_id, intent_id)
    assert response.status_code == 200, response.text
    binding = response.json()["binding"]
    assert binding["state"] == "applied"
    assert binding["mode"] == "enforce"
    assert binding["last_intent_id"] == intent_id
    assert binding["last_audit_id"]
    assert binding["last_verified_at"]
    assert "govgateway.record" in world.gov.operations()
    replay = world.record(STEWARD, binding_id, intent_id)
    assert replay.status_code == 200
    assert replay.json()["binding"]["last_audit_id"] == binding["last_audit_id"]


def test_record_refuses_an_unexecuted_intent(world: GatewayWorld) -> None:
    world.publish_grant(GRANT_1)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    drafted = world.apply(STEWARD, binding_id, key=KEY_1).json()["intent"]
    response = world.record(STEWARD, binding_id, drafted["intent_id"])
    assert response.status_code == 422
    assert _problem(response)["reason"] == "intent_not_recordable"
    assert world.gateway_binding().binding.state == "pending"


def test_record_of_an_unknown_intent_is_404(world: GatewayWorld) -> None:
    binding_id, _ = _enforced(world)
    response = world.record(STEWARD, binding_id, "00000000-0000-4000-8000-00000000ffff")
    assert response.status_code == 404


def test_record_and_check_need_govpolicy_manage(world: GatewayWorld) -> None:
    binding_id, intent_id = _enforced(world)
    assert world.record(ANALYST, binding_id, intent_id).status_code == 403
    assert world.check(ANALYST, binding_id).status_code == 403


def test_check_matches_then_detects_drift(world: GatewayWorld) -> None:
    binding_id, intent_id = _enforced(world)
    world.record(STEWARD, binding_id, intent_id)
    world.apim.calls.clear()
    clean = world.check(STEWARD, binding_id)
    assert clean.status_code == 200, clean.text
    assert clean.json()["drifted"] is False
    assert clean.json()["binding"]["binding"]["state"] == "applied"
    assert world.apim.writes() == []  # check is a dry run

    # Someone strips the include out of the product policy on the gateway.
    props, etag = world.apim.resources[P1]
    stripped = str(props["value"]).replace(
        f'<include-fragment fragment-id="{gov_fragment_id(binding_id)}" />', ""
    )
    assert stripped != props["value"]
    world.apim.resources[P1] = ({**props, "value": stripped}, etag)
    drifted = world.check(STEWARD, binding_id)
    assert drifted.status_code == 200, drifted.text
    assert drifted.json()["drifted"] is True
    assert drifted.json()["binding"]["binding"]["state"] == "drifted"
    assert drifted.json()["binding"]["binding"]["mode"] == "enforce"
    assert world.apim.writes() == []


def test_check_of_a_missing_fragment_is_drift(world: GatewayWorld) -> None:
    binding_id, intent_id = _enforced(world)
    world.record(STEWARD, binding_id, intent_id)
    del world.apim.resources[gov_fragment_path(binding_id)]
    response = world.check(STEWARD, binding_id)
    assert response.json()["drifted"] is True
    assert response.json()["reason"] == "governance_fragment_missing"


def test_check_without_a_recorded_apply_is_refused(world: GatewayWorld) -> None:
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.check(STEWARD, binding_id)
    assert response.status_code == 422
    assert _problem(response)["reason"] == "nothing_to_check"


def test_remove_restores_and_records_pending(world: GatewayWorld) -> None:
    before = None
    world.publish_grant(GRANT_1)
    before = str(world.apim.resources[P1][0]["value"])
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    canary = world.apply(STEWARD, binding_id, key=KEY_1).json()["intent"]["intent_id"]
    world.execute(canary)
    world.record(STEWARD, binding_id, canary)

    still = world.remove(STEWARD, binding_id, key=KEY_2)
    assert still.status_code == 422
    assert _problem(still)["reason"] == "binding_still_enforced"

    world.set_mode("audit")
    drafted = world.remove(STEWARD, binding_id, key=KEY_2)
    assert drafted.status_code == 201, drafted.text
    removal = drafted.json()["intent"]["intent_id"]
    world.execute(removal)
    assert gov_fragment_path(binding_id) not in world.apim.resources
    assert normalize_xml(str(world.apim.resources[P1][0]["value"])) == normalize_xml(before)
    recorded = world.record(STEWARD, binding_id, removal)
    assert recorded.status_code == 200, recorded.text
    assert recorded.json()["binding"]["state"] == "pending"
    assert recorded.json()["binding"]["mode"] == "audit"


def test_remove_with_nothing_applied_is_refused(world: GatewayWorld) -> None:
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.remove(STEWARD, binding_id, key=KEY_2)
    assert response.status_code == 422
    assert _problem(response)["reason"] == "nothing_to_remove"
