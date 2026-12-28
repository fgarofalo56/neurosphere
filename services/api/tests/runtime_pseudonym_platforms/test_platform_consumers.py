"""The API's other consumers of the credential seam off Azure (PRP-94): analytics, notification
channels and the capture key."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from neurosphere_api.notifications import keyvault
from neurosphere_api.notifications.service import NotificationsAdmin
from neurosphere_api.runtime.builders import ComponentUnavailableError
from neurosphere_api.runtime.builders import analytics as analytics_builder
from neurosphere_api.runtime.builders import interactions as interactions_builder
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform.auth_hooks import ANALYTICS_POOL, DATABRICKS_TOKEN
from neurosphere_core.platform.registry import PortName


class Context:
    """The slice of ``BuildContext`` these builders use."""

    def __init__(
        self, platform: str, ports: dict[PortName, Any], region: str = "eu-west-1"
    ) -> None:
        self.settings = Settings.model_validate({"platform": platform})
        self.environ: dict[str, str] = {}
        self.overrides = SimpleNamespace(backend=lambda _name: None)
        self.app = SimpleNamespace(state=SimpleNamespace())
        self.closed: list[Any] = []
        self._ports = ports

    def port(self, name: PortName, **_options: Any) -> Any:
        found = self._ports.get(name, "platform_backend_missing")
        if isinstance(found, str):
            raise ComponentUnavailableError(found)
        return found

    def on_shutdown(self, close: Any) -> None:
        self.closed.append(close)


async def _token() -> str:
    return "bearer-from-the-hook"


async def _pool() -> object:
    return object()


def _postgres(ctx: Context) -> None:
    settings = analytics_builder.AnalyticsSettings(backend="postgres", region="eu-west-1")
    analytics_builder._install(ctx, settings)  # type: ignore[arg-type]


def test_postgres_analytics_uses_the_platforms_database() -> None:
    ctx = Context("aws", {ANALYTICS_POOL: _pool})
    _postgres(ctx)
    assert ctx.app.state.analytics_adapter is not None
    assert ctx.app.state.analytics_region == "eu-west-1"


@pytest.mark.parametrize(
    ("ports", "reason"),
    [
        ({}, "analytics_executor_unavailable"),
        ({ANALYTICS_POOL: "postgres_auth_missing"}, "postgres_auth_missing"),
    ],
)
def test_postgres_analytics_says_why_it_is_off(ports: dict[PortName, Any], reason: str) -> None:
    with pytest.raises(ComponentUnavailableError) as caught:
        _postgres(Context("aws", ports))
    assert caught.value.reason == reason


def _databricks(ctx: Context) -> Any:
    config = SimpleNamespace(workspace_host="dbc-1.cloud.databricks.com", warehouse_id="w1")
    return analytics_builder._executor(ctx, config)  # type: ignore[arg-type]


async def test_databricks_off_azure_signs_in_with_the_hooks_token() -> None:
    ctx = Context("aws", {DATABRICKS_TOKEN: _token})
    executor = _databricks(ctx)
    assert await executor._headers() == {"Authorization": "Bearer bearer-from-the-hook"}
    for close in ctx.closed:
        await close()


@pytest.mark.parametrize(
    ("ports", "reason"),
    [
        ({}, "analytics_executor_unavailable"),
        (
            {DATABRICKS_TOKEN: "databricks_credential_unconfigured"},
            "databricks_credential_unconfigured",
        ),
    ],
)
def test_databricks_off_azure_never_builds_an_azure_credential(
    ports: dict[PortName, Any], reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("an Azure credential was built")

    monkeypatch.setattr(
        "neurosphere_core.platform.azure.databricks.DefaultAzureCredential", forbidden
    )
    with pytest.raises(ComponentUnavailableError) as caught:
        _databricks(Context("gcp", ports))
    assert caught.value.reason == reason


MOUNTED = {
    "kind": "kubernetes_secret",
    "kubernetes_secret_name": "hook",
    "kubernetes_secret_key": "url",
}
VAULTED = {"kind": "key_vault_secret", "secret_uri": "https://ns-kv.vault.azure.net/secrets/hook"}


@pytest.mark.parametrize(
    ("platform", "members", "accepted"),
    [
        ("azure", VAULTED, True),
        ("azure", MOUNTED, False),
        ("aws", MOUNTED, True),
        ("aws", VAULTED, False),
        ("kubernetes", {**MOUNTED, "kubernetes_secret_name": "a..b/"}, False),
        ("kubernetes", {"kind": "managed_identity"}, False),
    ],
)
def test_a_channel_takes_a_reference_its_platform_can_read(
    platform: str, members: dict[str, str], accepted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NS_PLATFORM", platform)
    service = NotificationsAdmin.__new__(NotificationsAdmin)
    service._cloud = "commercial"
    reference = CredentialReference.model_construct(**members)  # type: ignore[arg-type]
    if accepted:
        service._check_reference("/endpoint_credential", reference)
        return
    with pytest.raises(InvalidSchemaError) as caught:
        service._check_reference("/endpoint_credential", reference)
    assert caught.value.reason == "invalid_credential_reference"


async def test_the_test_send_reads_through_the_platforms_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_PLATFORM", "azure")
    assert isinstance(
        keyvault.default_secret_reader(CloudName.COMMERCIAL), keyvault.KeyVaultSecretReader
    )
    monkeypatch.setenv("NS_PLATFORM", "kubernetes")
    reader = keyvault.default_secret_reader(CloudName.COMMERCIAL)
    assert not isinstance(reader, keyvault.KeyVaultSecretReader)
    # No mount root is configured, so the read is refused with this module's one error.
    with pytest.raises(keyvault.NotificationCredentialUnavailableError) as caught:
        await reader.read(CredentialReference.model_validate(MOUNTED))
    assert caught.value.__context__ is None


@pytest.mark.parametrize("platform", ["aws", "gcp", "kubernetes"])
def test_content_capture_is_off_without_a_supported_key_service(platform: str) -> None:
    setting = SimpleNamespace(
        kek_provider="key_vault_key",
        kek_uri=SimpleNamespace(root="https://ns-kv.vault.azure.net/keys/content"),
    )
    with pytest.raises(ComponentUnavailableError) as caught:
        interactions_builder._interaction_settings(
            Context(platform, {}),  # type: ignore[arg-type]
            setting,  # type: ignore[arg-type]
        )
    assert caught.value.reason == "capture_key_wrap_unavailable"
