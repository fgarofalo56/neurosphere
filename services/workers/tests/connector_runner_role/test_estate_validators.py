"""Generic estate validators and the API creation path (PRP-117 item 3)."""

from __future__ import annotations

import dataclasses
import subprocess
import sys
from typing import Any

import pytest
from neurosphere_connector import ConnectorDescriptor, SettingSpec
from neurosphere_connector.descriptor import MAX_INTERVAL_SECONDS, RESERVED_SETTING_KEYS
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.connectors import OBSERVATION_KINDS, ConnectorConfigAdmin
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_workers.connector_config import VALIDATORS
from neurosphere_workers.connector_config.estate_validators import (
    CLOUD_UNSUPPORTED,
    ESTATE_VALIDATORS,
    estate_validator,
    load_descriptors,
)
from neurosphere_workers.connector_runner.schedule import MAX_INTERVAL_SECONDS as RUNNER_MAX

from .connector_runner_support import make_descriptor

CUSTOMER = "contoso"
ACTOR = "commercial:contoso:entra:person:p-" + "0c" * 32
DOMAIN = "commercial:contoso:neurosphere:domain:finance"
VAULT = "https://ns-kv.vault.azure.net/secrets/producer-key"
SALT = "https://ns-kv.vault.azure.net/secrets/salt/0123456789abcdef"
KV = {"kind": "key_vault_secret", "secret_uri": VAULT}
MI = {
    "kind": "managed_identity",
    "managed_identity_client_id": "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5",
}
ESTATE_KINDS = (
    "entra_identity",
    "purview",
    "unity_catalog",
    "m365_copilot",
    "github_copilot",
    "cursor",
    "openai_enterprise",
    "anthropic_claude",
    "entra_shadow_ai",
    "github_issues",
)


def _body(kind: str = "openai_enterprise", **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema_version": "1.0.0",
        "connector_id": f"{kind.replace('_', '-')}-main",
        "connector_kind": kind,
        "domain_ids": [DOMAIN],
        "settings": {},
        "credential": KV,
        "enabled": True,
    }
    body.update(over)
    return body


def _admin() -> ConnectorConfigAdmin:
    repo = InMemoryAdminConfigRepository(cloud="commercial")
    return ConnectorConfigAdmin(repo, cloud="commercial", validators=VALIDATORS)


def _pointers(exc: InvalidSchemaError) -> list[str]:
    return [i.pointer for i in (exc.errors or ())]


# -- the real VALIDATORS through ConnectorConfigAdmin ---------------------------------------------


def test_every_scaffolded_kind_has_a_validator_and_the_old_ones_are_kept() -> None:
    assert set(ESTATE_KINDS) <= set(VALIDATORS)
    assert set(ESTATE_KINDS) <= set(ESTATE_VALIDATORS)
    for old in ("gateway_poll", "foundry_discovery", "billing_export", "otel", "azure_monitor_ai"):
        assert old in VALIDATORS
        assert old not in ESTATE_VALIDATORS


#: Kinds a later PRP built: they take only the credential kinds their descriptor names.
#: PRP-118, PRP-120, PRP-121, PRP-122: managed identity only.
BUILT_KINDS = {
    "entra_identity": MI,
    "purview": MI,
    "unity_catalog": MI,
    "m365_copilot": MI,
    "github_copilot": KV,  # PRP-123: a Key Vault secret holding a GitHub token
    "anthropic_claude": KV,  # PRP-125: a Key Vault secret holding an Anthropic Admin API key
    "entra_shadow_ai": MI,  # PRP-126: managed identity only
}
#: Required settings of built kinds (PRP-121: the Unity workspace, warehouse and catalogs).
BUILT_SETTINGS = {
    "github_copilot": {"organization": "synthetic-org"},
    "m365_copilot": {"tenant_id": "11111111-2222-3333-4444-555555555555"},
    "unity_catalog": {
        "workspace_host": "adb-1.1.azuredatabricks.net",
        "warehouse_id": "w1",
        "catalogs": "main",
    },
}


@pytest.mark.parametrize("kind", ESTATE_KINDS)
async def test_a_not_built_kind_is_accepted_by_the_api(kind: str) -> None:
    over: dict[str, Any] = {"credential": BUILT_KINDS[kind]} if kind in BUILT_KINDS else {}
    if kind in BUILT_SETTINGS:
        over["settings"] = BUILT_SETTINGS[kind]
    write = await _admin().create(CUSTOMER, _body(kind, **over), updated_by=ACTOR)
    assert write.document.id.root == f"{kind.replace('_', '-')}-main"


async def test_entra_identity_refuses_a_key_vault_secret_credential() -> None:
    with pytest.raises(InvalidSchemaError):
        await _admin().create(CUSTOMER, _body("entra_identity"), updated_by=ACTOR)


async def test_a_managed_identity_credential_is_accepted_for_a_not_built_kind() -> None:
    await _admin().create(CUSTOMER, _body(credential=MI), updated_by=ACTOR)


async def test_an_unknown_setting_is_a_422_with_its_pointer() -> None:
    with pytest.raises(InvalidSchemaError) as info:
        await _admin().create(CUSTOMER, _body(settings={"tenant_id": "x"}), updated_by=ACTOR)
    assert info.value.reason == "connector_setting_unknown"
    assert _pointers(info.value) == ["/settings/tenant_id"]
    assert info.value.http_status == 422


async def test_an_unsupported_cloud_is_refused() -> None:
    repo = InMemoryAdminConfigRepository(cloud="government")
    admin = ConnectorConfigAdmin(repo, cloud="government", validators=VALIDATORS)
    body = _body(
        domain_ids=["government:contoso:neurosphere:domain:finance"],
        credential={
            "kind": "key_vault_secret",
            "secret_uri": "https://ns-kv.vault.usgovcloudapi.net/secrets/producer-key",
        },
    )
    with pytest.raises(InvalidSchemaError) as info:
        await admin.create(CUSTOMER, body, updated_by=ACTOR)
    assert info.value.reason == CLOUD_UNSUPPORTED == "connector_cloud_unsupported"
    assert _pointers(info.value) == ["/connector_kind"]


@pytest.mark.parametrize(
    "settings",
    [
        {"api_token": "tok_FAKE0000"},
        {"client_secret": "x"},
        {"password": "x"},
    ],
)
async def test_a_secret_named_setting_is_refused(settings: dict[str, Any]) -> None:
    with pytest.raises(InvalidSchemaError):
        await _admin().create(CUSTOMER, _body(settings=settings), updated_by=ACTOR)


async def test_a_secret_shaped_url_value_is_refused() -> None:
    with pytest.raises(InvalidSchemaError) as info:
        await _admin().create(
            CUSTOMER,
            _body(
                settings={"producer_vault_uri": "https://svc:hunter2fake@ns-kv.vault.azure.net/"}
            ),
            updated_by=ACTOR,
        )
    assert _pointers(info.value) == ["/settings/producer_vault_uri"]


async def test_a_second_config_of_the_same_kind_is_still_refused() -> None:
    admin = _admin()
    await admin.create(CUSTOMER, _body(), updated_by=ACTOR)
    with pytest.raises(Exception) as info:
        await admin.create(CUSTOMER, _body(connector_id="other-one"), updated_by=ACTOR)
    assert getattr(info.value, "reason", None) == "connector_kind_exists"


async def test_the_reserved_runner_settings_are_accepted_for_an_estate_kind() -> None:
    settings = {
        "interval_seconds": 900,
        "pseudonym_salt_uri": SALT,
        "producer_vault_uri": VAULT,
        "producer_id": "m365-poll",
        "source_id": "m365",
    }
    # producer_id names a producer: the admin warns (not in store) rather than refusing.
    write = await _admin().create(CUSTOMER, _body(settings=settings), updated_by=ACTOR)
    assert "producer_not_in_store" in write.warnings


def test_the_observation_kinds_gain_the_five_saas_kinds() -> None:
    for kind in (
        "m365_copilot",
        "github_copilot",
        "cursor",
        "openai_enterprise",
        "anthropic_claude",
    ):
        assert OBSERVATION_KINDS[kind] == "application"
    for kind in ("entra_identity", "purview", "unity_catalog", "entra_shadow_ai", "github_issues"):
        assert kind not in OBSERVATION_KINDS


# -- one descriptor, every rule ---


def _built(**over: Any) -> ConnectorDescriptor:
    settings = {
        "tenant_id": SettingSpec(key="tenant_id", type="string", required=True, max_length=36),
        "page_size": SettingSpec(key="page_size", type="integer", min_value=1, max_value=500),
        "include_idle": SettingSpec(key="include_idle", type="boolean"),
    }
    return dataclasses.replace(
        make_descriptor(clouds=("commercial", "government"), min_interval=60),
        settings=settings,
        credential_kinds=("key_vault_secret",),
        **over,
    )


def _config(settings: dict[str, Any], credential: dict[str, Any] | None = None) -> Any:
    from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig

    return ConnectorConfig.model_validate(_body(settings=settings, credential=credential or KV))


def _refusal(
    descriptor: ConnectorDescriptor, config: Any, cloud: str = "commercial"
) -> tuple[str, str]:
    with pytest.raises(InvalidSchemaError) as info:
        estate_validator(descriptor)(config, cloud=cloud)  # type: ignore[arg-type]
    return _pointers(info.value)[0], str(info.value.reason)


def test_a_valid_built_config_passes_and_names_its_producer() -> None:
    check = estate_validator(_built(emits_events=True))(
        _config(
            {
                "tenant_id": "t1",
                "page_size": 50,
                "include_idle": True,
                "producer_id": "p1",
                "source_id": "s1",
                "producer_vault_uri": VAULT,
            }
        ),
        cloud="commercial",
    )
    assert (check.producer_id, check.source_id) == ("p1", "s1")


@pytest.mark.parametrize(
    ("settings", "pointer", "reason"),
    [
        ({"tenant_id": "t", "nope": 1}, "/settings/nope", "connector_setting_unknown"),
        ({"tenant_id": 5}, "/settings/tenant_id", "connector_setting_type_invalid"),
        ({"tenant_id": "x" * 37}, "/settings/tenant_id", "connector_setting_out_of_bounds"),
        ({"tenant_id": ""}, "/settings/tenant_id", "connector_setting_out_of_bounds"),
        (
            {"tenant_id": "t", "page_size": 0},
            "/settings/page_size",
            "connector_setting_out_of_bounds",
        ),
        (
            {"tenant_id": "t", "page_size": 501},
            "/settings/page_size",
            "connector_setting_out_of_bounds",
        ),
        (
            {"tenant_id": "t", "page_size": True},
            "/settings/page_size",
            "connector_setting_type_invalid",
        ),
        (
            {"tenant_id": "t", "page_size": "7"},
            "/settings/page_size",
            "connector_setting_type_invalid",
        ),
        (
            {"tenant_id": "t", "include_idle": 1},
            "/settings/include_idle",
            "connector_setting_type_invalid",
        ),
        ({}, "/settings/tenant_id", "connector_setting_missing"),
        (
            {"tenant_id": "t", "interval_seconds": 59},
            "/settings/interval_seconds",
            "connector_setting_out_of_bounds",
        ),
        (
            {"tenant_id": "t", "interval_seconds": MAX_INTERVAL_SECONDS + 1},
            "/settings/interval_seconds",
            "connector_setting_out_of_bounds",
        ),
        (
            {"tenant_id": "t", "interval_seconds": "60"},
            "/settings/interval_seconds",
            "connector_setting_type_invalid",
        ),
        (
            {"tenant_id": "t", "pseudonym_salt_uri": "http://ns-kv.vault.azure.net/secrets/s"},
            "/settings/pseudonym_salt_uri",
            "credential_reference_invalid",
        ),
        (
            {"tenant_id": "t", "pseudonym_salt_uri": 5},
            "/settings/pseudonym_salt_uri",
            "connector_setting_type_invalid",
        ),
        (
            {"tenant_id": "t", "producer_id": ""},
            "/settings/producer_id",
            "connector_setting_out_of_bounds",
        ),
    ],
)
def test_each_setting_rule_names_its_pointer_and_reason(
    settings: dict[str, Any], pointer: str, reason: str
) -> None:
    got_pointer, got_reason = _refusal(_built(), _config(settings))
    assert got_pointer == pointer
    assert got_reason == reason


@pytest.mark.parametrize(
    "uri",
    [
        "https://ns-kv.vault.usgovcloudapi.net/secrets/s",  # the other cloud
        "https://vault.azure.net.evil.example/secrets/s",  # suffix as a substring
        "https://evilvault.azure.net/secrets/s",  # one label short
        "https://a.b.vault.azure.net/secrets/s",  # one label too many
        "https://ns-kv.vault.azure.net:8443/secrets/s",
        "https://ns-kv.vault.azure.net/keys/s",
        "https://ns-kv.vault.azure.net/secrets/s?x=1",
    ],
)
@pytest.mark.parametrize("key", ["pseudonym_salt_uri", "producer_vault_uri"])
def test_the_vault_settings_match_the_secret_grammar_and_the_cloud_host(key: str, uri: str) -> None:
    pointer, _reason = _refusal(_built(), _config({"tenant_id": "t", key: uri}))
    assert pointer == f"/settings/{key}"


def test_the_government_vault_is_accepted_on_government() -> None:
    gov = "https://ns-kv.vault.usgovcloudapi.net/secrets/s"
    estate_validator(_built())(
        _config({"tenant_id": "t", "pseudonym_salt_uri": gov}), cloud="government"
    )


@pytest.mark.parametrize("missing", ["producer_id", "source_id", "producer_vault_uri"])
def test_an_event_emitting_kind_needs_its_producer_settings(missing: str) -> None:
    settings = {
        "tenant_id": "t",
        "producer_id": "p1",
        "source_id": "s1",
        "producer_vault_uri": VAULT,
    }
    del settings[missing]
    pointer, reason = _refusal(_built(emits_events=True), _config(settings))
    assert (pointer, reason) == (f"/settings/{missing}", "connector_setting_missing")


def test_a_credential_kind_the_descriptor_does_not_accept_is_refused() -> None:
    pointer, reason = _refusal(_built(), _config({"tenant_id": "t"}, MI))
    assert (pointer, reason) == ("/credential/kind", "connector_credential_kind_unsupported")


def test_an_unsupported_cloud_is_refused_before_anything_else() -> None:
    descriptor = dataclasses.replace(_built(), supported_clouds=("commercial",))
    pointer, reason = _refusal(descriptor, _config({"nope": 1}), cloud="government")
    assert (pointer, reason) == ("/connector_kind", "connector_cloud_unsupported")


def test_required_settings_are_not_demanded_of_a_not_built_kind() -> None:
    descriptor = dataclasses.replace(
        _built(), status="not_built", not_built_reason="Not built yet: scheduled in PRP-1."
    )
    estate_validator(descriptor)(_config({}), cloud="commercial")
    # ... but a value it does carry is still checked.
    assert _refusal(descriptor, _config({"tenant_id": 5}))[1] == "connector_setting_type_invalid"


def test_the_runner_maximum_interval_is_one_number() -> None:
    assert MAX_INTERVAL_SECONDS == RUNNER_MAX
    assert {"interval_seconds", "producer_id", "source_id"} <= RESERVED_SETTING_KEYS


# -- discovery and import isolation ---


class _Entry:
    """Stands in for an ``EntryPoint``: a name and a ``load`` that returns or raises."""

    def __init__(self, name: str, loaded: object = None, *, error: bool = False) -> None:
        self.name = name
        self._loaded = loaded
        self._error = error

    def load(self) -> object:
        if self._error:
            raise ImportError("a broken connector package")
        return self._loaded


def test_one_broken_connector_package_does_not_stop_the_others() -> None:
    good = _built()
    found = load_descriptors(
        [  # type: ignore[list-item]
            _Entry("broken", error=True),
            _Entry(good.kind, good),
            _Entry("not_a_descriptor", object()),
            _Entry("other_name", good),  # kind differs from the entry name
            _Entry("dup", good),
            _Entry("dup", good),
        ]
    )
    assert set(found) == {good.kind}


def test_a_failing_entry_point_lookup_yields_no_validators() -> None:
    class Exploding:
        def __iter__(self) -> Any:
            raise OSError("metadata unreadable")

    assert load_descriptors(Exploding()) == {}  # type: ignore[arg-type]


def test_importing_the_validators_pulls_in_neither_the_runner_nor_httpcore() -> None:
    code = (
        "import sys\n"
        "import neurosphere_workers.connector_config.validators\n"
        "bad = [m for m in sys.modules if m == 'httpcore' or m.startswith('httpcore.') "
        "or m.startswith('neurosphere_workers.connector_runner')]\n"
        "print(bad)\n"
        "sys.exit(1 if bad else 0)\n"
    )
    done = subprocess.run(  # noqa: S603 - fixed interpreter, fixed code
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
