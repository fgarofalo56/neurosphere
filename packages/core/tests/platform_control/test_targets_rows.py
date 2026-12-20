"""PRP-108 item 2: the platform-control rows in the one action-kind table."""

from __future__ import annotations

import pytest
from neurosphere_api.actions.settings import (
    DEFAULT_ACTION_KINDS,
    ActionApiSettings,
    ActionKindPolicy,
)
from neurosphere_core.actions.targets import (
    ACTION_CONNECTORS,
    APIM_GATEWAY_CONNECTOR,
    DEPLOY_CONNECTOR,
    FOUNDRY_SWAP_CONNECTOR,
    PLATFORM_CONTROL_ACTION_KINDS,
    PLATFORM_CONTROL_CONNECTOR,
    TARGET_KIND_CONNECTORS,
    connector_name_for,
    connector_names_for,
    resolve_write_target,
)

FIVE = (
    "agent_version_approve",
    "agent_version_suspend",
    "capture_policy_change",
    "governance_policy_publish",
    "enforcement_mode_change",
)
GOVERNED_ENTITY_TYPES = (
    "agent_version",
    "capture_policy",
    "governance_policy",
    "enforcement_binding",
    "policy",
)


class _Registry:
    """A write-target source holding only the named connectors (each declares every action)."""

    def __init__(self, *names: str) -> None:
        self._names = set(names)

    def supports(self, name: str, action: str) -> bool:
        return name in self._names

    def get(self, name: str) -> str:
        return name


def test_the_constants() -> None:
    assert PLATFORM_CONTROL_CONNECTOR == "platform-control"
    assert frozenset(FIVE) == PLATFORM_CONTROL_ACTION_KINDS
    assert isinstance(PLATFORM_CONTROL_ACTION_KINDS, frozenset)


@pytest.mark.parametrize("kind", FIVE)
def test_each_kind_resolves_to_platform_control(kind: str) -> None:
    assert ACTION_CONNECTORS[kind] == PLATFORM_CONTROL_CONNECTOR
    assert connector_name_for(kind) == PLATFORM_CONTROL_CONNECTOR
    assert connector_names_for(kind)[0] == PLATFORM_CONTROL_CONNECTOR


@pytest.mark.parametrize("entity_type", GOVERNED_ENTITY_TYPES)
def test_no_entity_type_override_for_governed_state(entity_type: str) -> None:
    """An override by entity type would capture other kinds (PRP-112 gateway_policy_apply)."""
    assert entity_type not in TARGET_KIND_CONNECTORS
    for kind in FIVE:
        assert connector_name_for(kind, entity_type) == PLATFORM_CONTROL_CONNECTOR
    assert PLATFORM_CONTROL_CONNECTOR not in TARGET_KIND_CONNECTORS.values()


@pytest.mark.parametrize("kind", FIVE)
def test_advisory_until_the_connector_is_registered(kind: str) -> None:
    assert resolve_write_target(_Registry(APIM_GATEWAY_CONNECTOR), kind) is None
    registered = _Registry(PLATFORM_CONTROL_CONNECTOR)
    assert resolve_write_target(registered, kind) == PLATFORM_CONTROL_CONNECTOR


def test_existing_rows_are_unchanged() -> None:
    existing = {
        k: v for k, v in ACTION_CONNECTORS.items() if k not in PLATFORM_CONTROL_ACTION_KINDS
    }
    assert existing == {
        "deploy_plan_apply": DEPLOY_CONNECTOR,
        "deploy_uninstall": DEPLOY_CONNECTOR,
        "model_deployment_swap": FOUNDRY_SWAP_CONNECTOR,
        "budget_cap_change": APIM_GATEWAY_CONNECTOR,
        "grant_publish": APIM_GATEWAY_CONNECTOR,
        "grant_unpublish": APIM_GATEWAY_CONNECTOR,
        "mcp_server_publish": APIM_GATEWAY_CONNECTOR,
        "mcp_server_unpublish": APIM_GATEWAY_CONNECTOR,
        "gateway_mode_change": APIM_GATEWAY_CONNECTOR,
        "gateway_policy_apply": APIM_GATEWAY_CONNECTOR,  # PRP-112
        "lineage_push": "unity-catalog-lineage-push",  # PRP-121
        "ticket_create": "github-issues",  # PRP-133
    }
    assert dict(TARGET_KIND_CONNECTORS) == {
        "apim_backend": APIM_GATEWAY_CONNECTOR,
        "grant": APIM_GATEWAY_CONNECTOR,
        "purview_lineage": "purview-lineage-push",  # PRP-121
    }
    assert len(ACTION_CONNECTORS) == len(existing) + len(FIVE)


@pytest.mark.parametrize("kind", FIVE)
def test_each_kind_requires_approval_by_default(kind: str) -> None:
    assert DEFAULT_ACTION_KINDS[kind] == ActionKindPolicy(requires_approval=True)
    settings = ActionApiSettings()
    assert settings.requires_approval(kind)
    assert settings.confirmation_ttl_for(kind) == settings.approval_confirmation_ttl


def test_default_action_kinds_keep_the_existing_entry() -> None:
    assert set(DEFAULT_ACTION_KINDS) == {"model_deployment_swap", *FIVE}
    assert DEFAULT_ACTION_KINDS["model_deployment_swap"].requires_approval


def test_gateway_kinds_on_a_binding_still_reach_apim() -> None:
    assert connector_name_for("gateway_mode_change", "enforcement_binding") == (
        APIM_GATEWAY_CONNECTOR
    )
    assert connector_name_for("grant_unpublish", "policy") == APIM_GATEWAY_CONNECTOR
