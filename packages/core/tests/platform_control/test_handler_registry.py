"""``PlatformControlHandlers`` and the handler protocol (PRP-108 item 1)."""

from __future__ import annotations

import pytest
from neurosphere_core.actions.platform_control import (
    ACTION_KIND_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    PLATFORM_CONTROL_REASONS,
    AgentVersionHandler,
    CapturePolicyChangeHandler,
    DuplicateHandlerError,
    EnforcementModeChangeHandler,
    GovernancePolicyPublishHandler,
    InMemoryPriorStateStore,
    PlatformControlHandler,
    PlatformControlHandlers,
    _common,
)
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.interactions.policy_store import InMemoryCapturePolicyStore

from .pc_fixtures import audit_repo, policy_world

FIVE_KINDS = frozenset(
    {
        "agent_version_approve",
        "agent_version_suspend",
        "capture_policy_change",
        "governance_policy_publish",
        "enforcement_mode_change",
    }
)


def _handlers(cloud: str = "commercial") -> list[PlatformControlHandler]:
    world = policy_world(cloud)
    return [
        GovernancePolicyPublishHandler(
            policies=world.policies,
            bindings=world.bindings,
            lifecycle=world.lifecycle,
            catalog=world.catalog,
            snapshots=InMemoryPriorStateStore(),
            deployment_cloud=cloud,
        ),
        EnforcementModeChangeHandler(bindings=world.bindings, deployment_cloud=cloud),
        CapturePolicyChangeHandler(
            store=InMemoryCapturePolicyStore(),
            audit=audit_repo(),
            snapshots=InMemoryPriorStateStore(),
            deployment_cloud=cloud,
        ),
        AgentVersionHandler(
            catalog=InMemoryCatalogRepository(),
            snapshots=InMemoryPriorStateStore(),
            deployment_cloud=cloud,
        ),
    ]


def test_the_five_kinds_register_once_each() -> None:
    registry = PlatformControlHandlers(_handlers())

    assert registry.action_kinds == FIVE_KINDS
    assert len(registry) == 5
    assert list(registry) == sorted(FIVE_KINDS)
    assert registry.entity_types == frozenset(
        {"agent_version", "capture_policy", "governance_policy", "enforcement_binding"}
    )
    for handler in _handlers("government"):
        assert isinstance(handler, PlatformControlHandler)


def test_a_duplicate_kind_is_refused_and_nothing_is_added() -> None:
    first, *_ = _handlers()
    registry = PlatformControlHandlers([first])
    agent = _handlers()[3]
    registry.register(agent)

    with pytest.raises(DuplicateHandlerError):
        registry.register(_handlers()[3])

    assert registry.get("agent_version_approve") is agent
    assert len(registry) == 3


def test_require_names_the_mismatch() -> None:
    registry = PlatformControlHandlers(_handlers())

    assert "capture_policy_change" in registry
    assert registry.get("model_deployment_swap") is None
    registry.require("capture_policy_change", "capture_policy")
    with pytest.raises(InvalidSchemaError) as unknown:
        registry.require("model_deployment_swap", "model_deployment")
    with pytest.raises(InvalidSchemaError) as wrong_type:
        registry.require("capture_policy_change", "agent_version")

    assert unknown.value.reason == ACTION_KIND_MISMATCH
    assert wrong_type.value.reason == ACTION_KIND_MISMATCH


def test_the_effect_and_the_closed_reasons() -> None:
    assert EFFECT_NEUROSPHERE_STATE == "neurosphere_state"
    assert {
        "action_kind_mismatch",
        "cloud_boundary_mismatch",
        "point_cannot_enforce",
        "target_version_changed",
    } <= PLATFORM_CONTROL_REASONS


def test_a_deployment_cloud_outside_the_two_clouds_is_refused() -> None:
    with pytest.raises(ValueError):
        AgentVersionHandler(
            catalog=InMemoryCatalogRepository(),
            snapshots=InMemoryPriorStateStore(),
            deployment_cloud="aws",
        )


def test_tokens_round_trip_and_name_their_kind() -> None:
    token = _common.encode_token("capture_policy_change", {"target_id": "x", "version_after": 2})

    assert _common.decode_token(token, frozenset({"capture_policy_change"}))["version_after"] == 2
    with pytest.raises(InvalidSchemaError) as other:
        _common.decode_token(token, frozenset({"agent_version_approve"}))
    assert other.value.reason == ACTION_KIND_MISMATCH
