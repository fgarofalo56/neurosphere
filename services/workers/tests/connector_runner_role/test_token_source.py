"""Managed-identity token port: ``RunContext.tokens`` (PRP-117 item 3, clarification 19)."""

from __future__ import annotations

import dataclasses
import logging
import threading
from typing import Any

import pytest
from neurosphere_connector import RunContext, RunResult, TokenRefusedError
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.cloud import CloudName
from neurosphere_workers.connector_runner.reasons import (
    SCOPE_NOT_DECLARED,
    TOKEN_UNAVAILABLE,
    reason_of,
)
from neurosphere_workers.connector_runner.tokens import (
    ManagedIdentityTokens,
    managed_identity_factory,
)

from .connector_runner_support import (
    CUSTOMER,
    DOMAIN,
    FAKE_TOKEN,
    FakeClock,
    World,
    make_config,
    make_descriptor,
    run_once,
)

SCOPE = "https://graph.microsoft.com/.default"
OTHER_SCOPE = "https://api.securitycenter.microsoft.com/.default"
CLIENT_ID = "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5"


class _Access:
    def __init__(self, token: str, expires_on: float) -> None:
        self.token = token
        self.expires_on = expires_on


class FakeCredential:
    def __init__(self, calls: list[dict[str, Any]], clock: FakeClock, fail: bool) -> None:
        self._calls = calls
        self._clock = clock
        self._fail = fail
        self.closed = False

    def get_token(self, *scopes: str) -> _Access:
        self._calls[-1]["scopes"] = scopes
        self._calls[-1]["thread"] = threading.get_ident()
        if self._fail:
            raise RuntimeError(f"cannot reach {FAKE_TOKEN}")
        return _Access(FAKE_TOKEN, self._clock().timestamp() + 3600)

    def close(self) -> None:
        self.closed = True


class Factory:
    def __init__(self, clock: FakeClock, *, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.clock = clock
        self.fail = fail
        self.credentials: list[FakeCredential] = []

    def __call__(self, authority: str, client_id: str | None) -> FakeCredential:
        self.calls.append({"authority": authority, "client_id": client_id})
        credential = FakeCredential(self.calls, self.clock, self.fail)
        self.credentials.append(credential)
        return credential


def _with(credential: CredentialReference) -> ConnectorConfig:
    return make_config().model_copy(update={"credential": credential})


def _mi_config() -> ConnectorConfig:
    return _with(CredentialReference(kind="managed_identity", managed_identity_client_id=CLIENT_ID))


def _tokens(
    config: ConnectorConfig, factory: Factory, *, scopes: tuple[str, ...] = (SCOPE,)
) -> ManagedIdentityTokens:
    descriptor = dataclasses.replace(make_descriptor(), token_scopes=scopes)
    return ManagedIdentityTokens(
        config=config,
        descriptor=descriptor,
        cloud=CloudName.COMMERCIAL,
        clock=factory.clock,
        credential_factory=factory,
    )


async def test_mints_a_token_for_a_declared_scope_with_the_configured_identity() -> None:
    factory = Factory(FakeClock())
    token = await _tokens(_mi_config(), factory).get(SCOPE)
    assert isinstance(token, SecretValue)
    assert token.reveal() == FAKE_TOKEN
    assert factory.calls[0]["client_id"] == CLIENT_ID
    assert factory.calls[0]["authority"] == "login.microsoftonline.com"
    assert factory.calls[0]["scopes"] == (SCOPE,)
    assert factory.credentials[0].closed
    assert FAKE_TOKEN not in repr(token) + str(token) + f"{token}"


async def test_the_blocking_sdk_call_runs_off_the_event_loop_thread() -> None:
    factory = Factory(FakeClock())
    await _tokens(_mi_config(), factory).get(SCOPE)
    assert factory.calls[0]["thread"] != threading.get_ident()


async def test_a_scope_the_descriptor_does_not_declare_is_refused_before_any_credential() -> None:
    factory = Factory(FakeClock())
    tokens = _tokens(_mi_config(), factory)
    with pytest.raises(TokenRefusedError) as info:
        await tokens.get(OTHER_SCOPE)
    assert info.value.reason == SCOPE_NOT_DECLARED
    assert factory.calls == []
    assert OTHER_SCOPE not in str(info.value)


async def test_a_config_without_a_managed_identity_is_refused_before_any_credential() -> None:
    factory = Factory(FakeClock())
    with pytest.raises(TokenRefusedError) as info:  # credential None
        await _tokens(make_config(), factory).get(SCOPE)
    assert info.value.reason == TOKEN_UNAVAILABLE
    key_vault = _with(
        CredentialReference(
            kind="key_vault_secret",
            secret_uri="https://kv-fake.vault.azure.net/secrets/x",  # noqa: S106
        )
    )
    with pytest.raises(TokenRefusedError) as info:
        await _tokens(key_vault, factory).get(SCOPE)
    assert info.value.reason == TOKEN_UNAVAILABLE
    assert factory.calls == []


async def test_a_failing_credential_is_one_reason_code_without_detail() -> None:
    factory = Factory(FakeClock(), fail=True)
    with pytest.raises(TokenRefusedError) as info:
        await _tokens(_mi_config(), factory).get(SCOPE)
    assert info.value.reason == TOKEN_UNAVAILABLE
    assert FAKE_TOKEN not in str(info.value) + repr(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__
    assert factory.credentials[0].closed


async def test_a_token_is_reused_until_shortly_before_it_expires() -> None:
    factory = Factory(FakeClock())
    tokens = _tokens(_mi_config(), factory)
    await tokens.get(SCOPE)
    await tokens.get(SCOPE)
    assert len(factory.calls) == 1
    factory.clock.advance(3600 - 60)  # inside the renewal margin
    await tokens.get(SCOPE)
    assert len(factory.calls) == 2


def test_reason_of_maps_a_refusal_to_its_code() -> None:
    assert reason_of(TokenRefusedError(SCOPE_NOT_DECLARED)) == SCOPE_NOT_DECLARED
    assert reason_of(TokenRefusedError("Not A Code")) == TOKEN_UNAVAILABLE


# -- through the runner ---------------------------------------------------------------------------


async def _run_asking_for(scope: str, config: ConnectorConfig, caplog: pytest.LogCaptureFixture):  # type: ignore[no-untyped-def]
    async def collect(ctx: RunContext) -> RunResult:
        await ctx.tokens.get(scope)
        return RunResult()

    world = World()
    descriptor = dataclasses.replace(make_descriptor(collect=collect), token_scopes=(SCOPE,))
    runner = world.runner([descriptor], [config])
    with caplog.at_level(logging.DEBUG):
        await run_once(runner)
    return await world.statuses.get(CUSTOMER, config.connector_id.root), world


async def test_runner_records_scope_not_declared_as_a_hard_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    status, _world = await _run_asking_for(OTHER_SCOPE, _mi_config(), caplog)
    assert status is not None
    assert (status.state, status.reason) == ("failing", SCOPE_NOT_DECLARED)
    assert OTHER_SCOPE not in caplog.text


async def test_runner_records_a_missing_identity_as_credential_unavailable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    status, _world = await _run_asking_for(SCOPE, make_config(), caplog)
    assert status is not None
    assert (status.state, status.reason) == ("failing", TOKEN_UNAVAILABLE)
    assert DOMAIN not in (status.reason or "")


async def test_a_run_context_built_by_the_runner_exposes_tokens() -> None:
    seen: list[object] = []

    async def collect(ctx: RunContext) -> RunResult:
        seen.append(ctx.tokens)
        return RunResult()

    world = World()
    await run_once(world.runner([make_descriptor(collect=collect)], [make_config()]))
    assert isinstance(seen[0], ManagedIdentityTokens)
    assert repr(seen[0]) == "ManagedIdentityTokens(...)"


async def test_no_client_id_means_the_system_assigned_identity() -> None:
    factory = Factory(FakeClock())
    config = _with(CredentialReference.model_validate({"kind": "managed_identity"}))
    await _tokens(config, factory).get(SCOPE)
    assert factory.calls[0]["client_id"] is None


@pytest.fixture
def ambient(monkeypatch: pytest.MonkeyPatch) -> None:
    """Credentials in the environment that a managed identity reference must not pick up."""
    for name in ("AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_CLIENT_SECRET", "AZURE_USERNAME"):
        monkeypatch.setenv(name, "ambient")


@pytest.mark.parametrize("client_id", [None, CLIENT_ID])
@pytest.mark.parametrize(
    ("cloud", "authority"),
    [
        (CloudName.COMMERCIAL, "login.microsoftonline.com"),
        (CloudName.GOVERNMENT, "login.microsoftonline.us"),
    ],
)
async def test_connector_tokens_use_the_referenced_identity_and_no_ambient_credential(
    ambient: None,
    monkeypatch: pytest.MonkeyPatch,
    client_id: str | None,
    cloud: CloudName,
    authority: str,
) -> None:
    built: list[tuple[str, dict[str, Any]]] = []
    clock = FakeClock()

    def record(name: str) -> Any:
        def build(**kwargs: Any) -> FakeCredential:
            built.append((name, kwargs))
            return FakeCredential([{}], clock, False)

        return build

    for name in ("DefaultAzureCredential", "ManagedIdentityCredential"):
        monkeypatch.setattr(f"azure.identity.{name}", record(name))
    reference = CredentialReference(kind="managed_identity", managed_identity_client_id=client_id)
    tokens = ManagedIdentityTokens(
        config=_with(reference),
        descriptor=dataclasses.replace(make_descriptor(), token_scopes=(SCOPE,)),
        cloud=cloud,
        clock=clock,
    )
    await tokens.get(SCOPE)
    assert built == [
        ("ManagedIdentityCredential", {"client_id": client_id, "authority": authority})
    ]


def test_the_sdk_accepts_the_arguments_and_logs_no_ambient_client_id(
    ambient: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from azure.identity import ManagedIdentityCredential

    for name in ("IDENTITY_ENDPOINT", "MSI_ENDPOINT", "AZURE_FEDERATED_TOKEN_FILE"):
        monkeypatch.delenv(name, raising=False)
    with caplog.at_level(logging.INFO, logger="azure.identity"):
        credential = managed_identity_factory("login.microsoftonline.us", None)
    credential.close()
    assert isinstance(credential, ManagedIdentityCredential)
    # The SDK names the identity it chose; with none it is the system-assigned one.
    assert [r.getMessage() for r in caplog.records] == ["ManagedIdentityCredential will use IMDS"]


def test_on_aks_the_pods_workload_identity_is_used(
    ambient: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for name in ("IDENTITY_ENDPOINT", "MSI_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AZURE_AUTHORITY_HOST", "https://login.microsoftonline.us/")
    monkeypatch.setenv("AZURE_FEDERATED_TOKEN_FILE", "unused")
    with caplog.at_level(logging.INFO, logger="azure.identity"):
        managed_identity_factory("login.microsoftonline.us", None).close()
    assert "workload identity with client_id: ambient" in caplog.text
