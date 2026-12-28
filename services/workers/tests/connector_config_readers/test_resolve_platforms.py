"""PRP-94: a stored connector credential of each kind, resolved on each ``NS_PLATFORM``."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

import pytest
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.connectors import ConnectorConfigAdmin
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.ports.secrets import SecretReader as CoreSecretReader
from neurosphere_core.platform.secret_refs import accepted_credential_kinds
from neurosphere_workers.connector_config import keyvault, resolve
from neurosphere_workers.connector_config.validators import VALIDATORS
from neurosphere_workers.runtime.factories import RuntimeConfig
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings
from pydantic import SecretStr

CANARY = "zcanaryz" + uuid.uuid4().hex
CUSTOMER, ACTOR = "synthco", "commercial:synthco:entra:person:p-" + "0c" * 32
REFERENCES: dict[str, dict[str, str]] = {
    "key_vault_secret": {"secret_uri": "https://ns-kv.vault.azure.net/secrets/producer-key"},
    "aws_secrets_manager": {
        "secret_arn": "arn:aws:secretsmanager:eu-west-1:123456789012:secret:ns/producer-a1b2c3"
    },
    "gcp_secret_manager": {
        "secret_version_name": "projects/acme-prod-1/secrets/producer/versions/latest"
    },
    "kubernetes_secret": {"kubernetes_secret_name": "producer", "kubernetes_secret_key": "key"},
    "vault_kv": {"vault_mount": "secret", "vault_path": "ns/producer", "vault_key": "key"},
    "workload_identity": {
        "workload_identity_subject": "arn:aws:iam::123456789012:role/apps/ns-api"
    },
}
SUPPORTED = {
    "aws": {"aws_secrets_manager", "kubernetes_secret", "vault_kv"},
    "gcp": {"gcp_secret_manager", "kubernetes_secret", "vault_kv"},
    "kubernetes": {"kubernetes_secret", "vault_kv"},
}
CELLS = [(platform, kind) for platform in SUPPORTED for kind in REFERENCES]


def _reference(kind: str) -> dict[str, str]:
    return {"kind": kind, **REFERENCES[kind]}


def _body(kind: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "connector_id": "gateway-poll-main",
        "connector_kind": "gateway_poll",
        "domain_ids": ["commercial:synthco:neurosphere:domain:d1"],
        "settings": {"api_base_url": "http://api.invalid"},
        "credential": _reference(kind),
        "enabled": True,
    }


class Reader:
    """Stands in for the platform's registered reader."""

    failure: Exception | None = None

    def __init__(self) -> None:
        self.asked: list[CredentialReference] = []

    async def read(self, reference: CredentialReference) -> SecretStr:
        self.asked.append(reference)
        if self.failure is not None:
            raise self.failure
        return SecretStr(CANARY)


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Reader:
    found = Reader()
    monkeypatch.setattr(keyvault, "open_secret_reader", lambda _settings: found)
    for name in ("NS_GATEWAY_POLL_PRODUCER_SECRET", "NS_WORKER_CONNECTOR_CONFIG_SOURCE"):
        monkeypatch.delenv(name, raising=False)
    return found


async def _resolve(platform: str, kind: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("NS_PLATFORM", platform)
    repository = InMemoryAdminConfigRepository(cloud="commercial")
    repository.accepted_kinds = frozenset(REFERENCES)
    await repository.create(
        CUSTOMER, "connector_config", "gateway-poll-main", _body(kind), updated_by=ACTOR
    )
    cfg = RuntimeConfig(Settings(), WorkerSettings(), StoreSettings(), AuthSettings())
    async with ClientLifetime() as lifetime:
        return await resolve.resolve_gateway_poll_settings(cfg, lifetime, repository=repository)


@pytest.mark.parametrize(("platform", "kind"), CELLS)
async def test_the_kind_table(
    platform: str,
    kind: str,
    reader: Reader,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    if kind in SUPPORTED[platform]:
        settings = await _resolve(platform, kind, monkeypatch)
        assert settings.producer_secret.get_secret_value() == CANARY
        assert [r.kind for r in reader.asked] == [kind]
        assert CANARY not in repr(settings) + caplog.text
        return
    with pytest.raises(RoleConfigError) as caught:
        await _resolve(platform, kind, monkeypatch)
    assert caught.value.reason == "credential_reference_invalid"
    assert reader.asked == []


async def test_a_failed_read_idles_the_role_with_one_reason(
    reader: Reader, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    reader.failure = PortUnavailableError("credential_unavailable", CANARY)
    with pytest.raises(RoleConfigError) as caught:
        await _resolve("kubernetes", "kubernetes_secret", monkeypatch)
    assert caught.value.reason == "connector_credential_unavailable"
    assert CANARY not in f"{caught.value!r} {caplog.text}"


@pytest.mark.parametrize("platform", ["azure", *SUPPORTED])
def test_the_production_reader_of_each_platform(
    platform: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NS_PLATFORM", platform)
    built = resolve.build_reader(CloudName.COMMERCIAL, client_id=None, timeout=1.0)
    assert isinstance(built, CoreSecretReader)
    expected = (
        keyvault.KeyVaultSecretReader if platform == "azure" else keyvault.PlatformSecretReader
    )
    assert type(built) is expected
    assert keyvault.SecretReader is CoreSecretReader


async def test_a_deployment_without_configuration_reads_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Through the installed entry points: no mount root is configured, so nothing is allowed."""
    monkeypatch.setenv("NS_PLATFORM", "kubernetes")
    reference = CredentialReference.model_validate(_reference("kubernetes_secret"))
    with pytest.raises(keyvault.ConnectorCredentialUnavailableError) as caught:
        await keyvault.PlatformSecretReader().read(reference)
    assert caught.value.__context__ is None


def _admin(platform: str) -> tuple[ConnectorConfigAdmin, InMemoryAdminConfigRepository]:
    repository = InMemoryAdminConfigRepository(cloud="commercial")
    kinds = accepted_credential_kinds(platform)
    repository.accepted_kinds = kinds
    admin = ConnectorConfigAdmin(
        repository, cloud="commercial", validators=VALIDATORS, accepted_kinds=kinds
    )
    return admin, repository


@pytest.mark.parametrize(("platform", "kind"), [*CELLS, *(("azure", kind) for kind in REFERENCES)])
async def test_only_a_reference_that_can_be_read_is_stored(
    platform: str, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NS_PLATFORM", platform)
    admin, repository = _admin(platform)
    allowed: Mapping[str, set[str]] = {"azure": {"key_vault_secret"}, **SUPPORTED}
    if kind in allowed[platform]:
        written = await admin.create(CUSTOMER, _body(kind), updated_by=ACTOR)
        assert written.document.version.root == 1
        return
    with pytest.raises(InvalidSchemaError) as caught:
        await admin.create(CUSTOMER, _body(kind), updated_by=ACTOR)
    assert caught.value.reason == "credential_kind_not_enabled"
    assert await repository.list_by_kind(CUSTOMER, "connector_config") == []


def test_azure_still_accepts_exactly_its_two_kinds() -> None:
    assert accepted_credential_kinds("azure") == {"key_vault_secret", "managed_identity"}
