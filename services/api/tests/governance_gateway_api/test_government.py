"""PRP-112 criterion 8: Government, observe mode and no connector never draft and say why."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from govgateway_api_harness import (  # pyright: ignore[reportMissingImports]
    GRANT_1,
    STEWARD,
    GatewayWorld,
    registration,
)
from govpolicy_api_harness import VIEWER  # pyright: ignore[reportMissingImports]
from neurosphere_api.governance.enforcement.gateway.service import (
    GOVERNMENT_MESSAGE,
    OBSERVE_MESSAGE,
    GatewayEnforcementService,
)
from neurosphere_core.governance.policy.store import StoredBinding

KEY = "idem-gov-government-001"


def _problem(response: Any) -> dict[str, Any]:
    assert response.headers["content-type"].startswith("application/problem+json"), response.text
    return response.json()


def _gateway_item(world: GatewayWorld) -> dict[str, Any]:
    items = world.call("GET", VIEWER, world.bindings_path()).json()["items"]
    return next(i for i in items if i["binding"]["point"] == "gateway")


def test_observe_mode_gateway_is_refused_before_drafting(monkeypatch: pytest.MonkeyPatch) -> None:
    world = GatewayWorld.build(monkeypatch, gateway=registration(mode="observe"))
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.apply(STEWARD, binding_id, key=KEY)
    assert response.status_code == 409, response.text
    problem = _problem(response)
    assert problem["reason"] == "gateway_observe_mode"
    assert problem["detail"] == OBSERVE_MESSAGE
    assert world.apim.writes() == []
    assert [g["mode"] for g in _gateway_item(world)["gateways"]] == ["observe"]


def test_government_gateway_is_audit_only(monkeypatch: pytest.MonkeyPatch) -> None:
    gateway = registration(mode="observe", cloud="government")
    world = GatewayWorld.build(monkeypatch, gateway=gateway)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.apply(STEWARD, binding_id, key=KEY)
    assert response.status_code == 409, response.text
    problem = _problem(response)
    assert problem["reason"] == "government_audit_only"
    assert problem["detail"] == GOVERNMENT_MESSAGE
    assert world.apim.writes() == []


def test_without_a_gateway_registry_nothing_is_drafted(monkeypatch: pytest.MonkeyPatch) -> None:
    world = GatewayWorld.build(monkeypatch, with_gateway_plane=False)
    world.publish_grant(GRANT_1)
    world.set_mode("enforce")
    binding_id = world.gateway_binding().binding.binding_id.root
    response = world.apply(STEWARD, binding_id, key=KEY)
    assert response.status_code == 409
    assert _problem(response)["reason"] == "gateway_registry_unavailable"
    assert _gateway_item(world)["gateways"] == []


def test_a_government_binding_states_audit_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Government deployment's bindings: the view says so and nothing can be drafted."""
    world = GatewayWorld.build(monkeypatch)
    stored = world.gateway_binding()
    gov_binding = stored.binding.model_copy(
        update={"cloud": type(stored.binding.cloud)("government")}
    )
    gov = StoredBinding(
        binding=gov_binding, etag=stored.etag, version=stored.version, retired=False
    )
    service = GatewayEnforcementService(world.plane)
    scope = world.scope()
    view = asyncio.run(service.view(scope, gov_binding.domain_id.root, gov))
    assert view.advisory == GOVERNMENT_MESSAGE
    assert view.note is None  # nothing claims enforcement


def test_a_targeted_binding_on_an_observe_gateway_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    world = GatewayWorld.build(monkeypatch, gateway=registration(mode="observe"))
    stored = world.gateway_binding()
    from neurosphere_contracts.actions.v1.target_ref import TargetRef

    target = TargetRef(
        canonical_id=f"commercial:contoso:apim:apim_gateway:{'gw-' + 'e' * 32}",
        entity_type="apim_gateway",
    )
    targeted = StoredBinding(
        binding=stored.binding.model_copy(update={"target": target}),
        etag=stored.etag,
        version=stored.version,
        retired=False,
    )
    service = GatewayEnforcementService(world.plane, gateways=_plane_of(world))
    view = asyncio.run(service.view(world.scope(), stored.binding.domain_id.root, targeted))
    assert view.advisory == OBSERVE_MESSAGE
    assert view.gateway_id == "gw-" + "e" * 32


def _plane_of(world: GatewayWorld) -> Any:
    from neurosphere_api.gateway.dependencies import STATE_ATTRIBUTE

    return getattr(world.gov.composed.app.state, STATE_ATTRIBUTE)
