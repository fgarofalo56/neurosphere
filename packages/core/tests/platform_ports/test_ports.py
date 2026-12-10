"""PRP-85 item 3: neutral port Protocols, in-memory twins and platform errors."""

from __future__ import annotations

import importlib
import inspect
from pathlib import Path

import pytest
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.cloud import load_settings
from neurosphere_core.errors.taxonomy import (
    CapabilityUnavailableError,
    NeuroSphereError,
    NotFoundError,
)
from neurosphere_core.payload.wire import HubMessage, HubMessageKind
from neurosphere_core.platform import errors as platform_errors
from neurosphere_core.platform import ports
from neurosphere_core.platform.errors import (
    AlreadyExistsError,
    ErrorTranslator,
    PortUnavailableError,
)
from neurosphere_core.platform.ports.events import EventPublisher
from neurosphere_core.platform.ports.memory import (
    InMemoryEventPublisher,
    InMemorySecretReader,
    InMemoryTelemetryExporterFactory,
    InMemoryTokenProvider,
)
from neurosphere_core.platform.ports.secrets import SecretReader
from neurosphere_core.platform.ports.telemetry import (
    TelemetryExporterFactory,
    TelemetryExporters,
)
from neurosphere_core.platform.ports.tokens import AccessToken, TokenProvider
from pydantic import SecretStr, ValidationError

_PLATFORM_DIR = Path(ports.__file__).resolve().parent.parent


def _message(source_id: str = "src-1", event_id: str = "ev-1") -> HubMessage:
    return HubMessage(
        kind=HubMessageKind.TELEMETRY,
        event_id=event_id,
        cloud="commercial",
        customer_id="cust-1",
        source_id=source_id,
        producer_id="prod-1",
        received_at="2026-12-09T00:00:00Z",
        data={"k": 1},
    )


def _reference(name: str = "db-password") -> CredentialReference:
    return CredentialReference(
        kind="key_vault_secret",
        secret_uri=f"https://vault-one.vault.azure.net/secrets/{name}",
    )


@pytest.mark.parametrize(
    ("twin", "protocol"),
    [
        (InMemoryEventPublisher(), EventPublisher),
        (InMemorySecretReader(), SecretReader),
        (InMemoryTokenProvider(), TokenProvider),
        (InMemoryTelemetryExporterFactory(), TelemetryExporterFactory),
    ],
)
def test_in_memory_twin_satisfies_protocol(twin: object, protocol: type) -> None:
    assert isinstance(twin, protocol)


def test_error_translator_is_runtime_checkable() -> None:
    class Translator:
        def translate(self, exc: BaseException) -> NeuroSphereError | None:
            return None

    assert isinstance(Translator(), ErrorTranslator)
    assert not isinstance(object(), ErrorTranslator)


async def test_publish_records_partition_key() -> None:
    publisher = InMemoryEventPublisher()
    first, second = _message("src-1", "e1"), _message("src-2", "e2")
    await publisher.publish([first, second])
    assert publisher.published == [
        ("cust-1|src-1", first),
        ("cust-1|src-2", second),
    ]
    assert publisher.published[0][0] == first.partition_key()


async def test_token_provider_refreshes_after_expiry_not_before() -> None:
    now = [1_000_000.0]
    provider = InMemoryTokenProvider(lifetime_seconds=600, skew_seconds=60, clock=lambda: now[0])
    first = await provider.get_token("scope-a")
    assert isinstance(first, AccessToken)
    assert isinstance(first.token, SecretStr)
    assert first.expires_on == 1_000_600

    now[0] += 500  # still outside the skew window
    assert await provider.get_token("scope-a") is first
    assert provider.mint_count == 1

    now[0] += 41  # inside the 60 s skew window of expires_on
    second = await provider.get_token("scope-a")
    assert second is not first
    assert second.token.get_secret_value() != first.token.get_secret_value()
    assert provider.mint_count == 2

    await provider.get_token("scope-b")  # a different scope set mints separately
    assert provider.mint_count == 3
    await provider.close()
    assert provider.closed


def test_access_token_is_frozen_and_hides_value() -> None:
    token = AccessToken(token=SecretStr("s3cret"), expires_on=1)
    assert "s3cret" not in repr(token)
    with pytest.raises(ValidationError):
        token.expires_on = 2  # type: ignore[misc]


async def test_secret_reader_returns_secret_str_and_errors_on_unknown() -> None:
    reader = InMemorySecretReader()
    known = _reference("known")
    reader.put(known, "value-1")
    value = await reader.read(known)
    assert isinstance(value, SecretStr)
    assert value.get_secret_value() == "value-1"
    with pytest.raises(NotFoundError) as info:
        await reader.read(_reference("unknown"))
    assert info.value.reason == "secret_not_found"


def test_telemetry_factory_returns_empty_exporters(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("NS_ENV", "NS_CLOUD", "NS_PLATFORM"):
        monkeypatch.delenv(key, raising=False)
    exporters = InMemoryTelemetryExporterFactory()(load_settings())
    assert isinstance(exporters, TelemetryExporters)
    assert not exporters.metric_readers
    assert not exporters.span_processors


def test_errors() -> None:
    err = PortUnavailableError("platform_backend_missing")
    assert isinstance(err, CapabilityUnavailableError)
    assert err.reason == "platform_backend_missing"
    exists = AlreadyExistsError("doc exists")
    assert isinstance(exists, NeuroSphereError)
    assert exists.reason == "already_exists"
    assert platform_errors.__all__ == [
        "AlreadyExistsError",
        "ErrorTranslator",
        "PortUnavailableError",
    ]


@pytest.mark.parametrize("name", ports.__all__)
def test_every_exported_name_imports(name: str) -> None:
    assert getattr(ports, name) is not None


def test_new_protocols_are_runtime_checkable() -> None:
    for protocol in (EventPublisher, SecretReader, TokenProvider, TelemetryExporterFactory):
        assert getattr(protocol, "_is_runtime_protocol", False), protocol


def test_designated_protocols_runtime_checkable_report() -> None:
    """Informational: designated Protocols are re-exported unchanged, whatever their flag."""
    designated = {
        name: getattr(ports, name)
        for name in ports.__all__
        if inspect.isclass(getattr(ports, name))
        and getattr(getattr(ports, name), "_is_protocol", False)
    }
    assert "DocBackend" in designated
    assert "AuthorizedSearch" in designated


def test_no_consumer_or_object_store_defined_under_platform() -> None:
    for path in _PLATFORM_DIR.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "class EventConsumer" not in text, path
        assert "class ObjectStore" not in text, path
    assert not hasattr(ports, "EventConsumer")
    assert not hasattr(ports, "ObjectStore")


def test_ports_package_imports_no_vendor_sdk() -> None:
    import subprocess
    import sys

    code = (
        "import sys, neurosphere_core.platform.ports, neurosphere_core.platform.registry;"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'azure','boto3','botocore','aiobotocore','asyncpg','aiokafka'} "
        "or m.startswith('google.cloud') or m.startswith('google.auth'));"
        "print(bad[:5]); raise SystemExit(1 if bad else 0)"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [sys.executable, "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_lazy_names_resolve_to_the_defining_module() -> None:
    for name, source in ports.LAZY.items():
        assert getattr(ports, name) is getattr(importlib.import_module(source), name)
    with pytest.raises(AttributeError):
        ports.__getattr__("NotAPort")
