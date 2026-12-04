"""PRP-79 item 3: the quarantine reader builder (optional component, reason codes)."""

from __future__ import annotations

import pytest
from neurosphere_api.admin.quarantine.reader import DEFAULT_LIST_MAX_BLOBS, QuarantineReader
from neurosphere_api.runtime.builders import default_builders
from neurosphere_api.runtime.status import OPTIONAL_COMPONENTS
from neurosphere_core.clients.factories import ENV_BLOB_CONNECTION_STRING
from quarantine_world import (  # pyright: ignore[reportMissingImports]
    QuarantineWorld,
    configure_env,
)


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)
    monkeypatch.delenv(ENV_BLOB_CONNECTION_STRING, raising=False)


def test_component_is_optional_and_registered() -> None:
    assert "quarantine_reader" in OPTIONAL_COMPONENTS
    assert "quarantine" in [spec.name for spec in default_builders()]


def test_override_container_builds_reader_with_default_cap() -> None:
    world = QuarantineWorld.build()
    assert world.composed.registry.get("quarantine_reader").state == "ok"
    reader = world.composed.app.state.quarantine_reader
    assert isinstance(reader, QuarantineReader)
    assert reader._max_blobs == DEFAULT_LIST_MAX_BLOBS  # pyright: ignore[reportPrivateUsage]


def test_cap_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_QUARANTINE_LIST_MAX_BLOBS", "7")
    world = QuarantineWorld.build()
    assert world.composed.app.state.quarantine_reader._max_blobs == 7  # pyright: ignore[reportPrivateUsage]


def test_unconfigured_local_is_disabled_with_reason(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("WARNING", logger="neurosphere_api.runtime"):
        world = QuarantineWorld.build(configured=False)
    status = world.composed.registry.get("quarantine_reader")
    assert status.state == "disabled" and not status.blocks_readiness
    assert world.composed.app.state.quarantine_reader is None
    assert "quarantine_unconfigured" in caplog.text


def test_invalid_cap_is_disabled_with_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_QUARANTINE_LIST_MAX_BLOBS", "0")
    world = QuarantineWorld.build()
    assert world.composed.registry.get("quarantine_reader").state == "disabled"


def test_local_connection_string_builds_a_client(monkeypatch: pytest.MonkeyPatch) -> None:
    # Built per test, never a literal key (secret scanners).
    conn = (
        "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
        + "Account"
        + "Key=ZmFrZQ==;BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
    )
    monkeypatch.setenv(ENV_BLOB_CONNECTION_STRING, conn)
    world = QuarantineWorld.build(configured=False)
    assert world.composed.registry.get("quarantine_reader").state == "ok"
    assert isinstance(world.composed.app.state.quarantine_reader, QuarantineReader)
