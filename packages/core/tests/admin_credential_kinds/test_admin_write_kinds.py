"""PRP-86 criteria 5 and 7: every admin write path refuses a credential kind not enabled here.

Connector configs (SaaS and estate), system settings and notification channels all store their
credential through ``validate_admin_body`` (the store) and, for connector configs, also through
``check_credential_reference`` (the connector admin). With the default ``accepted_kinds`` a new
kind is refused with reason ``credential_kind_not_enabled`` and nothing is stored; with the kind
enabled the exact-member checks run; a Government deployment never accepts a new kind.
"""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.connectors import (
    ConnectorConfigAdmin,
    ConnectorKindValidator,
    KindCheck,
)
from neurosphere_core.admin.models import ALL_KINDS, AZURE_KINDS, validate_admin_body
from neurosphere_core.errors import InvalidSchemaError

from .kinds_fixtures import NEW_REFERENCES, SECRET_STORE_KINDS

CUSTOMER = "contoso"
ACTOR = "commercial:contoso:entra:person:p-" + "0d" * 32
NEW_KINDS = tuple(NEW_REFERENCES)


def _connector(credential: dict[str, Any], cloud: str = "commercial") -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "connector_id": "estate-main",
        "connector_kind": "gateway_poll",
        "domain_ids": [f"{cloud}:contoso:neurosphere:domain:finance"],
        "settings": {"interval_seconds": 600},
        "credential": credential,
        "enabled": True,
    }


def _setting(credential: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "setting_key": "copilot",
        "enabled": True,
        "copilot": {
            "endpoint": "https://aoai-ns-contoso.openai.azure.com/",
            "deployment": "gpt-4-1-copilot",
            "api_version": "2025-04-01-preview",
            "resource_id": "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/"
            "rg-ai/providers/Microsoft.CognitiveServices/accounts/aoai-ns-contoso",
            "credential": credential,
        },
    }


def _channel(credential: dict[str, Any], cloud: str = "commercial") -> dict[str, Any]:
    return {
        "schema_version": "1.2.0",
        "cloud": cloud,
        "customer_id": CUSTOMER,
        "domain_id": f"{cloud}:contoso:neurosphere:domain:support",
        "channel_id": "ops-webhook",
        "display_name": "Operations webhook",
        "kind": "webhook",
        "allowed_host": "hooks.contoso.test",
        "endpoint_credential": credential,
        "hmac_credential": credential,
        "local_sink": False,
        "local_sink_url": None,
        "enabled": True,
    }


BODIES = {
    "connector_config": _connector,
    "system_setting": _setting,
    "notification_channel": _channel,
}


def _cases() -> list[tuple[str, str]]:
    out = []
    for admin_kind in BODIES:
        kinds = SECRET_STORE_KINDS if admin_kind == "notification_channel" else NEW_KINDS
        out += [(admin_kind, kind) for kind in kinds]
    return out


@pytest.mark.parametrize(("admin_kind", "kind"), _cases())
def test_default_accepted_kinds_refuse_new_kinds(admin_kind: str, kind: str) -> None:
    body = BODIES[admin_kind](NEW_REFERENCES[kind])
    with pytest.raises(InvalidSchemaError) as caught:
        validate_admin_body(admin_kind, body, customer_id=CUSTOMER, cloud="commercial")
    assert caught.value.reason == "credential_kind_not_enabled"
    assert str(caught.value) == "credential reference is invalid"


@pytest.mark.parametrize(("admin_kind", "kind"), _cases())
def test_enabled_kind_runs_the_exact_member_checks(admin_kind: str, kind: str) -> None:
    body = BODIES[admin_kind](NEW_REFERENCES[kind])
    validate_admin_body(
        admin_kind, body, customer_id=CUSTOMER, cloud="commercial", accepted_kinds=ALL_KINDS
    )
    other = "vault_key" if kind != "vault_kv" else "secret_arn"
    value = "username" if other == "vault_key" else NEW_REFERENCES["aws_secrets_manager"][other]
    extra = BODIES[admin_kind]({**NEW_REFERENCES[kind], other: value})
    with pytest.raises(InvalidSchemaError) as caught:
        validate_admin_body(
            admin_kind, extra, customer_id=CUSTOMER, cloud="commercial", accepted_kinds=ALL_KINDS
        )
    assert caught.value.reason == "credential_reference_invalid"


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_government_refuses_new_kinds_on_every_write_path(kind: str) -> None:
    for admin_kind, build in (("connector_config", _connector), ("notification_channel", _channel)):
        if admin_kind == "notification_channel" and kind not in SECRET_STORE_KINDS:
            continue
        body = build(NEW_REFERENCES[kind], "government")
        with pytest.raises(InvalidSchemaError) as caught:
            validate_admin_body(
                admin_kind, body, customer_id=CUSTOMER, cloud="government", accepted_kinds=ALL_KINDS
            )
        assert caught.value.reason == "credential_kind_not_enabled"
    with pytest.raises(InvalidSchemaError):
        validate_admin_body(
            "system_setting",
            _setting(NEW_REFERENCES[kind]),
            customer_id=CUSTOMER,
            cloud="government",
            accepted_kinds=ALL_KINDS,
        )


@pytest.mark.parametrize("kind", ["key_vault_secret", "managed_identity"])
def test_azure_kinds_are_unchanged(kind: str) -> None:
    credential = (
        {"kind": kind, "secret_uri": "https://ns-kv.vault.azure.net/secrets/producer"}
        if kind == "key_vault_secret"
        else {"kind": kind, "managed_identity_client_id": "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5"}
    )
    validate_admin_body(
        "connector_config", _connector(credential), customer_id=CUSTOMER, cloud="commercial"
    )
    assert kind in AZURE_KINDS


def _validator() -> ConnectorKindValidator:
    def validate(config: Any, *, cloud: str) -> KindCheck:
        return KindCheck(producer_id="apim-gateway-poll", source_id="apim")

    return validate


@pytest.mark.parametrize("kind", NEW_KINDS)
async def test_connector_admin_stores_nothing(kind: str) -> None:
    repo = InMemoryAdminConfigRepository(cloud="commercial")
    admin = ConnectorConfigAdmin(
        repo, cloud="commercial", validators={"gateway_poll": _validator()}
    )
    with pytest.raises(InvalidSchemaError) as caught:
        await admin.create(CUSTOMER, _connector(NEW_REFERENCES[kind]), updated_by=ACTOR)
    assert caught.value.reason == "credential_kind_not_enabled"
    assert await repo.list_by_kind(CUSTOMER, "connector_config", include_retired=True) == []


@pytest.mark.parametrize(("admin_kind", "kind"), _cases())
async def test_admin_store_stores_nothing(admin_kind: str, kind: str) -> None:
    repo = InMemoryAdminConfigRepository(cloud="commercial")
    with pytest.raises(InvalidSchemaError) as caught:
        await repo.create(
            CUSTOMER,
            admin_kind,
            "doc-1",
            BODIES[admin_kind](NEW_REFERENCES[kind]),
            updated_by=ACTOR,
        )
    assert caught.value.reason == "credential_kind_not_enabled"
    assert await repo.list_by_kind(CUSTOMER, admin_kind, include_retired=True) == []


def test_runtime_name_guard_accepts_reference_members_only_under_credential() -> None:
    # Stored settings are re-validated dumped WITH nulls, so every CredentialReference member
    # name appears; the name guard must accept them under "credential" and nowhere else.
    from neurosphere_core.admin.runtime.validators import refuse_credential_names

    nulls = dict.fromkeys(
        ("secret_arn", "secret_version_name", "kubernetes_secret_key", "vault_key")
    )
    refuse_credential_names({"copilot": {"credential": {"kind": "managed_identity", **nulls}}})
    with pytest.raises(InvalidSchemaError) as caught:
        refuse_credential_names({"copilot": {"secret_arn": None}})
    assert caught.value.reason == "credential_in_setting"
