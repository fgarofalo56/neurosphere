"""Settings refusals, bucket mapping, the startup probe and the factory."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest
from neurosphere_adapters_objectstore import factory
from neurosphere_adapters_objectstore.probe import probe_atomic_create
from neurosphere_adapters_objectstore.registration import register
from neurosphere_adapters_objectstore.settings import (
    PURPOSES,
    bucket_name,
    load_objectstore_settings,
)
from neurosphere_core.cloud.settings import Settings
from neurosphere_core.errors import ForbiddenError
from neurosphere_core.objectstore import InMemoryObjectStore
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendContext, BackendRegistry, PortName
from neurosphere_workers.archive.settings import ArchiveSettings
from neurosphere_workers.quarantine.blob import QuarantineSettings
from neurosphere_workers.runtime.backends import OBJECT_PURPOSES


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STORAGE_EMULATOR_HOST", raising=False)


def test_purposes_and_bucket_defaults_match_the_workers() -> None:
    assert PURPOSES == OBJECT_PURPOSES
    archive = ArchiveSettings.model_fields["container"].default
    quarantine = QuarantineSettings.model_fields["container"].default
    assert {p: bucket_name({}, p) for p in PURPOSES} == {
        "archive": archive,
        "quarantine": quarantine,
        "replay": archive,
        "lifecycle_archive": archive,
    }


def test_bucket_variables_are_the_workers_own() -> None:
    environ = {"NS_ARCHIVE_CONTAINER": "arch-x", "ns_quarantine_container": "quar-x"}
    assert bucket_name(environ, "replay") == "arch-x"
    assert bucket_name(environ, "quarantine") == "quar-x"
    with pytest.raises(PortUnavailableError):
        bucket_name({"NS_ARCHIVE_CONTAINER": "ab"}, "archive")
    with pytest.raises(ValueError, match="unknown object store purpose"):
        bucket_name({}, "audit")


def test_local_defaults_point_at_the_compose_fragments() -> None:
    settings = load_objectstore_settings({}, env="local")
    assert settings.s3_endpoint_url == "http://127.0.0.1:29000"
    assert settings.gcs_api_endpoint == "http://127.0.0.1:29443"
    assert (settings.s3_region, settings.s3_force_path_style, settings.gcs_project) == (
        "us-east-1",
        True,
        "local",
    )


def test_outside_local_nothing_is_defaulted_and_https_is_accepted() -> None:
    settings = load_objectstore_settings({}, env="prod")
    assert (settings.s3_endpoint_url, settings.gcs_api_endpoint, settings.s3_region) == (
        None,
        None,
        None,
    )
    assert settings.s3_force_path_style is False
    own = load_objectstore_settings(
        {
            "NS_OBJECTSTORE_S3_ENDPOINT_URL": "https://store.internal:9000",
            "NS_OBJECTSTORE_S3_FORCE_PATH_STYLE": "true",
        },
        env="prod",
    )
    assert (own.s3_endpoint_url, own.s3_force_path_style) == ("https://store.internal:9000", True)


@pytest.mark.parametrize(
    ("variable", "value", "reason"),
    [
        ("NS_OBJECTSTORE_S3_ENDPOINT_URL", "http://hidden-value", "objectstore_config"),
        ("NS_OBJECTSTORE_S3_ENDPOINT_URL", "hidden-value", "objectstore_config"),
        (
            "NS_OBJECTSTORE_S3_ENDPOINT_URL",
            "https://user:local@hidden-value",
            "objectstore_static_credential",
        ),
        ("NS_OBJECTSTORE_GCS_API_ENDPOINT", "https://hidden-value", "objectstore_config"),
        ("STORAGE_EMULATOR_HOST", "hidden-value", "objectstore_config"),
        ("NS_OBJECTSTORE_S3_ACCESS_KEY_ID", "hidden-value", "objectstore_static_credential"),
        ("NS_OBJECTSTORE_S3_SECRET_ACCESS_KEY", "hidden-value", "objectstore_static_credential"),
        ("NS_GCS_CREDENTIALS_JSON", "hidden-value", "objectstore_static_credential"),
        ("ns_s3_secret_key", "hidden-value", "objectstore_static_credential"),
    ],
)
def test_refused_outside_local(variable: str, value: str, reason: str) -> None:
    with pytest.raises(PortUnavailableError) as caught:
        load_objectstore_settings({variable: value}, env="prod")
    assert caught.value.reason == reason
    assert str(caught.value).upper().find(variable.upper()) >= 0
    assert str(caught.value).find("hidden-value") == -1


def test_process_emulator_variable_is_refused_outside_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STORAGE_EMULATOR_HOST", "http://127.0.0.1:29443")
    with pytest.raises(PortUnavailableError):
        load_objectstore_settings({}, env="prod")


class _Overwriting(InMemoryObjectStore):
    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        await self.put(name, data, metadata=metadata)
        return True


class _ClaimsRefusalButOverwrites(InMemoryObjectStore):
    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        created = await self.head(name) is None
        await self.put(name, data, metadata=metadata)
        return created


class _AlwaysRefuses(InMemoryObjectStore):
    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        await super().put_if_absent(name, data, metadata=metadata)
        return False


async def _names(store: InMemoryObjectStore) -> list[str]:
    return [i.name async for i in store.list("")]


async def test_probe_passes_and_cleans_up() -> None:
    store = InMemoryObjectStore()
    await probe_atomic_create(store)
    assert await _names(store) == []


@pytest.mark.parametrize("broken", [_Overwriting, _ClaimsRefusalButOverwrites, _AlwaysRefuses])
async def test_probe_refuses_and_cleans_up(broken: type[InMemoryObjectStore]) -> None:
    store = broken()
    with pytest.raises(PortUnavailableError) as caught:
        await probe_atomic_create(store)
    assert caught.value.reason == "objectstore_atomic_create_unsupported"
    assert await _names(store) == []


async def test_probe_cleanup_failure_keeps_the_probe_result() -> None:
    class _NoDelete(_Overwriting):
        async def delete(self, name: str) -> None:
            raise ForbiddenError("no delete")

    with pytest.raises(PortUnavailableError):
        await probe_atomic_create(_NoDelete())


async def test_blocking_probe_works_on_a_running_loop() -> None:
    factory._probe_blocking(InMemoryObjectStore())  # pyright: ignore[reportArgumentType]
    with pytest.raises(PortUnavailableError):
        factory._probe_blocking(_Overwriting())  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize("backend", ["s3", "gcs"])
def test_only_writing_purposes_are_probed(backend: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    probed: list[object] = []
    monkeypatch.setattr(factory, "_probe_blocking", probed.append)
    for purpose in PURPOSES:
        factory.build_object_store(backend, purpose, environ={}, env="local")
    assert len(probed) == 2


def test_a_failed_probe_fails_the_build(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_: object) -> None:
        raise PortUnavailableError("objectstore_atomic_create_unsupported")

    monkeypatch.setattr(factory, "_probe_blocking", refuse)
    with pytest.raises(PortUnavailableError):
        factory.build_object_store("s3", "archive", environ={}, env="local")


@dataclass(frozen=True, kw_only=True)
class _Context(BackendContext):
    options: Mapping[str, Any] = field(default_factory=dict[str, Any])


class _Lifetime:
    def __init__(self) -> None:
        self.registered: list[object] = []

    def register(self, resource: Any) -> Any:
        self.registered.append(resource)
        return resource


def _context(lifetime: Any, **options: Any) -> _Context:
    settings = Settings()
    return _Context(
        settings=settings,
        platform_profile=settings.platform_profile,
        environ={},
        lifetime=lifetime,
        options=options,
    )


@pytest.mark.parametrize(
    ("target", "kind"),
    [
        (DeploymentTarget.AWS, "S3ObjectStore"),
        (DeploymentTarget.KUBERNETES, "S3ObjectStore"),
        (DeploymentTarget.GCP, "GcsObjectStore"),
    ],
)
def test_registered_backend_per_target(target: DeploymentTarget, kind: str) -> None:
    registry = BackendRegistry()
    register(registry)
    lifetime = _Lifetime()
    store = registry.for_target(target).create(
        PortName.object_store, _context(lifetime, purpose="replay")
    )
    assert type(store).__name__ == kind
    assert lifetime.registered == [store]


def test_registration_options_are_strict() -> None:
    registry = BackendRegistry()
    register(registry)
    backends = registry.for_target(DeploymentTarget.AWS)
    with pytest.raises(TypeError):
        backends.create(PortName.object_store, _context(_Lifetime(), purpos="replay"))
    with pytest.raises(ValueError, match="purpose"):
        backends.create(PortName.object_store, _context(_Lifetime(), purpose="other"))
    with pytest.raises(ValueError, match="purpose"):
        backends.create(PortName.object_store, _context(_Lifetime()))
    with pytest.raises(TypeError):
        backends.create(PortName.object_store, _context(None, purpose="replay"))
