"""PRP-88 item 6a: worker backend selection, the non-Azure refusal and strict options."""

from __future__ import annotations

from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, ClassVar

import azure.cosmos
import azure.cosmos.aio
import azure.eventhub.aio
import azure.identity
import azure.identity.aio
import azure.storage.blob.aio
import neurosphere_core.platform.registry as registry_module
import pytest
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import CapabilityUnavailableError
from neurosphere_core.objectstore import ObjectStore
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendRegistry, PortName
from neurosphere_workers.ingestion import wiring
from neurosphere_workers.runtime import backends_azure, factories
from neurosphere_workers.runtime.backends import (
    OBJECT_PURPOSES,
    WorkerPortName,
    select_worker_backends,
)
from neurosphere_workers.runtime.roles import ROLE_NAMES, RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings

REWIRED_ROLES = ("ingestion", "projections", "aggregates", "lifecycle")
NON_AZURE = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)
#: Every Azure client constructor the workers reach; each is replaced by a tripwire off Azure.
CONSTRUCTORS = (
    "create_cosmos_client",
    "create_eventhub_consumer",
    "create_checkpoint_store",
    "DefaultAzureCredential",
    "AzureBlobExportSource",
    "AzureBillingConnector",
    "AzureMonitorAiPoller",
    "CosmosCatalogRepository",
)


def _config(platform: DeploymentTarget = DeploymentTarget.AZURE) -> factories.RuntimeConfig:
    return factories.RuntimeConfig(
        Settings(env="local", platform=platform),
        WorkerSettings(),
        StoreSettings(),
        AuthSettings(customer_id="synthco"),  # type: ignore[arg-type]
    )


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_PLATFORM", raising=False)
    monkeypatch.delenv("NS_INTERACTION_CONTENT_CONTAINER", raising=False)
    # These tests are about a platform with NO adapter; the installed ones register ports (PRP-89).
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [])


def _no_azure_clients(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace every Azure client constructor, wherever the rewired roles reach it."""
    called: list[str] = []

    def tripwire(name: str) -> Any:
        def fail(*_a: Any, **_k: Any) -> Any:
            called.append(name)
            raise AssertionError(f"{name} must not run off Azure")

        return fail

    for module in (backends_azure, factories, wiring):
        for name in (*CONSTRUCTORS, "ContainerClient", "SyncCosmosClient"):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, tripwire(name))
    return called


# -- selection -----------------------------------------------------------------------------------


def test_azure_is_the_default_platform() -> None:
    backends = select_worker_backends(Settings(env="local"))
    assert backends.target is DeploymentTarget.AZURE
    assert backends.azure is not None
    for port in (
        PortName.event_consumer,
        PortName.object_store,
        PortName.catalog_repository,
        WorkerPortName.documents,
        WorkerPortName.ingestion_stores,
        WorkerPortName.price_snapshot_loader,
    ):
        assert backends.supports(port)


def test_azure_never_loads_entry_points(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(self: BackendRegistry, group: str = "") -> None:
        raise AssertionError("entry points must not load on Azure")

    monkeypatch.setattr(BackendRegistry, "load_entry_points", boom)
    for settings in (Settings(env="local"), Settings(env="local", platform=DeploymentTarget.AZURE)):
        assert select_worker_backends(settings).azure is not None


@pytest.mark.parametrize("target", NON_AZURE)
def test_other_targets_load_entry_points_and_register_nothing_yet(
    monkeypatch: pytest.MonkeyPatch, target: DeploymentTarget
) -> None:
    loaded: list[str] = []
    original = BackendRegistry.load_entry_points

    def spy(self: BackendRegistry, group: str = "neurosphere.backends") -> None:
        loaded.append(group)
        original(self, group)

    monkeypatch.setattr(BackendRegistry, "load_entry_points", spy)
    backends = select_worker_backends(Settings(env="local", platform=target))
    assert loaded == ["neurosphere.backends"]
    assert backends.target is target
    assert backends.azure is None
    assert not backends.supports(PortName.event_consumer)
    assert not backends.supports(WorkerPortName.documents)


# -- non-Azure refusal -----------------------------------------------------------------------------


@pytest.mark.parametrize("target", NON_AZURE)
@pytest.mark.parametrize("role", REWIRED_ROLES)
async def test_a_rewired_role_refuses_to_build_off_azure(
    monkeypatch: pytest.MonkeyPatch, target: DeploymentTarget, role: str
) -> None:
    called = _no_azure_clients(monkeypatch)
    async with ClientLifetime() as lifetime:
        with pytest.raises(PortUnavailableError) as info:
            await factories.BUILDERS[role](_config(target), lifetime)
    assert isinstance(info.value, CapabilityUnavailableError)
    assert info.value.code == "capability_unavailable"
    assert info.value.reason == "platform_backend_missing"
    assert called == []


ROLES_6B = (
    "actions",
    "hitl_timers",
    "recommendations",
    "evaluation",
    "gateway_poll",
    "gateway_poll_configured",
)


@pytest.mark.parametrize("target", NON_AZURE)
@pytest.mark.parametrize("role", ROLES_6B)
async def test_an_item_6b_role_refuses_to_build_off_azure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, target: DeploymentTarget, role: str
) -> None:
    monkeypatch.setenv("NS_WORKER_REC_SOURCE", "archive")
    monkeypatch.setenv("NS_WORKER_EVAL_DATA_DIR", str(tmp_path))
    if role == "gateway_poll_configured":
        monkeypatch.setenv("NS_GATEWAY_POLL_DOMAIN_IDS", "d1")
        monkeypatch.setenv("NS_GATEWAY_POLL_PRODUCER_SECRET", "x")
        monkeypatch.setenv("NS_API_BASE_URL", "http://api.test")
    called = _no_azure_clients(monkeypatch)
    builder = factories.BUILDERS[role.removesuffix("_configured")]
    async with ClientLifetime() as lifetime:
        with pytest.raises(PortUnavailableError) as info:
            await builder(_config(target), lifetime)
    assert info.value.code == "capability_unavailable"
    assert info.value.reason == "platform_backend_missing"
    assert called == []


#: PRP-88 item 6c: idle and configured paths of the six remaining roles.
ROLES_6C = (
    "foundry_discovery",
    "foundry_discovery_configured",
    "billing_export",
    "billing_export_configured",
    "azure_monitor_ai",
    "azure_monitor_ai_configured",
    "detections",
    "policy_eval",
    "notifications",
    "connector_runner",
)
#: Roles whose builder module is not owned by the runtime: refused by ``role_factories``
#: before the builder runs (the builder objects themselves are pinned by their own tests).
ROLES_REFUSED_BY_FACTORY = ("detections", "policy_eval")


@pytest.mark.parametrize("target", NON_AZURE)
@pytest.mark.parametrize("role", ROLES_6C)
async def test_an_item_6c_role_refuses_to_build_off_azure(
    monkeypatch: pytest.MonkeyPatch, target: DeploymentTarget, role: str
) -> None:
    base = role.removesuffix("_configured")
    if role == "foundry_discovery_configured":
        monkeypatch.setenv("NS_FOUNDRY_DISCOVERY_PROJECTS", "res/proj")
        monkeypatch.setenv("NS_FOUNDRY_DISCOVERY_DOMAIN_ID", "d1")
    if role == "billing_export_configured":
        monkeypatch.setenv(
            "NS_BILLING_EXPORT_STORAGE_ACCOUNT_URL", "https://x.blob.core.windows.net"
        )
        monkeypatch.setenv("NS_BILLING_EXPORT_CONTAINER", "c")
        monkeypatch.setenv("NS_BILLING_EXPORT_MANIFEST_BLOB", "m.json")
    if role == "azure_monitor_ai_configured":
        monkeypatch.setenv("NS_AZURE_MONITOR_AI_DOMAIN_ID", "d1")
    called = _no_azure_clients(monkeypatch)
    cfg = _config(target)
    async with ClientLifetime() as lifetime:
        if base in ROLES_REFUSED_BY_FACTORY:
            factory = factories.role_factories(cfg, (base,))[base]
            with pytest.raises(RoleConfigError) as config_info:
                await factory(lifetime)
            assert config_info.value.reason == "platform_backend_missing"
        else:
            with pytest.raises(PortUnavailableError) as info:
                await factories.BUILDERS[base](cfg, lifetime)
            assert info.value.code == "capability_unavailable"
            assert info.value.reason == "platform_backend_missing"
    assert called == []


async def test_the_supervisor_sees_a_config_failure_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = _no_azure_clients(monkeypatch)
    cfg = _config(DeploymentTarget.KUBERNETES)
    factory = factories.role_factories(cfg, ("ingestion",))["ingestion"]
    async with ClientLifetime() as lifetime:
        with pytest.raises(RoleConfigError) as info:
            await factory(lifetime)
    assert info.value.reason == "platform_backend_missing"
    assert called == []


# -- strict options and purposes -----------------------------------------------------------------


class _Container:
    """Records the container a blob client was asked for."""

    names: ClassVar[list[str]] = []

    @classmethod
    def from_connection_string(cls, _conn: str, container_name: str, **_kw: Any) -> _Container:
        cls.names.append(container_name)
        return cls()

    async def close(self) -> None:
        return None


@pytest.fixture
def blob_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _Container.names = []
    monkeypatch.setattr(backends_azure, "ContainerClient", _Container)
    monkeypatch.setenv("NS_BLOB_CONNECTION_STRING", "UseDevelopmentStorage" + "=true")
    monkeypatch.setenv("NS_ARCHIVE_CONTAINER", "arch-x")
    monkeypatch.setenv("NS_QUARANTINE_CONTAINER", "quar-x")


async def test_unknown_option_keys_raise(blob_env: None) -> None:
    settings = Settings(env="local")
    backends = select_worker_backends(settings)
    async with ClientLifetime() as lifetime:
        with pytest.raises(TypeError, match="bogus"):
            backends.port(
                PortName.object_store, settings, lifetime=lifetime, purpose="archive", bogus=1
            )
        with pytest.raises(TypeError, match="bogus"):
            await backends.aport(WorkerPortName.documents, settings, lifetime=lifetime, bogus=1)
        with pytest.raises(TypeError, match="bogus"):
            backends.port(WorkerPortName.price_snapshot_loader, settings, bogus=1)
        with pytest.raises(TypeError, match="bogus"):
            backends.port(PortName.event_consumer, settings, lifetime=lifetime, bogus=1)
    assert _Container.names == []


async def test_an_unknown_or_missing_purpose_raises(blob_env: None) -> None:
    settings = Settings(env="local")
    backends = select_worker_backends(settings)
    async with ClientLifetime() as lifetime:
        with pytest.raises(ValueError, match="purpose"):
            backends.port(PortName.object_store, settings, lifetime=lifetime, purpose="nope")
        with pytest.raises(ValueError, match="purpose"):
            backends.port(PortName.object_store, settings, lifetime=lifetime)
    assert _Container.names == []


@pytest.mark.parametrize(
    ("purpose", "container"),
    [
        ("archive", "arch-x"),
        ("replay", "arch-x"),
        ("lifecycle_archive", "arch-x"),
        ("quarantine", "quar-x"),
    ],
)
async def test_each_purpose_maps_to_its_container_settings(
    blob_env: None, purpose: str, container: str
) -> None:
    settings = Settings(env="local")
    async with ClientLifetime() as lifetime:
        store = select_worker_backends(settings).port(
            PortName.object_store, settings, lifetime=lifetime, purpose=purpose
        )
        assert isinstance(store, ObjectStore)
    assert _Container.names == [container]


def test_the_purposes_are_the_documented_four() -> None:
    assert set(OBJECT_PURPOSES) == {"archive", "quarantine", "replay", "lifecycle_archive"}


# -- the installed adapters ------------------------------------------------------------------------

#: Every Azure client class a role could build, wherever its module imported it from.
AZURE_CLIENT_CLASSES = (
    azure.cosmos.CosmosClient,
    azure.cosmos.aio.CosmosClient,
    azure.eventhub.aio.EventHubConsumerClient,
    azure.identity.DefaultAzureCredential,
    azure.identity.aio.DefaultAzureCredential,
    azure.storage.blob.aio.ContainerClient,
)
#: Every role but the three PRP-90 serves off Azure (ingestion, projections, aggregates). Each still
#: misses a store (PRP-91) or needs the Azure identity, and must not build any Azure client.
ROLES_STILL_REFUSED = tuple(
    name for name in ROLE_NAMES if name not in ("ingestion", "projections", "aggregates")
)


@pytest.mark.parametrize("target", NON_AZURE)
@pytest.mark.parametrize("role", ROLES_STILL_REFUSED)
async def test_a_role_still_refuses_with_the_real_adapters_and_a_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, target: DeploymentTarget, role: str
) -> None:
    """``worker_documents`` is registered now, so each of these roles is stopped by a port of
    its own; with a complete database configuration none may reach an Azure constructor."""
    if role == "recommendations":
        monkeypatch.setenv("NS_WORKER_REC_SOURCE", "archive")
    if role == "evaluation":
        monkeypatch.setenv("NS_WORKER_EVAL_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(registry_module, "entry_points", entry_points)  # undo ``_env``
    for name in ("SCHEMA", "SSLMODE"):
        monkeypatch.delenv(f"NS_POSTGRES_{name}", raising=False)
    for name, value in {
        "HOST": "127.0.0.1",
        "PORT": "1",
        "DATABASE": "neurosphere",
        "USER": "nobody",
        "AUTH": "password",
        "PASSWORD": "unused",
    }.items():
        monkeypatch.setenv(f"NS_POSTGRES_{name}", value)
    monkeypatch.setenv("NS_COSMOS_KEY", "unused")
    constructed: list[str] = []

    def tripwire(self: object, *_args: Any, **_kwargs: Any) -> None:
        constructed.append(type(self).__qualname__)
        raise AssertionError("an Azure client must not be built off Azure")

    for cls in AZURE_CLIENT_CLASSES:
        monkeypatch.setattr(cls, "__init__", tripwire)

    cfg = _config(target)
    async with ClientLifetime() as lifetime:
        # The adapter is loaded and its configuration is complete: a port it has does build.
        backends = select_worker_backends(cfg.settings)
        store = backends.port(WorkerPortName.admin_config, cfg.settings, lifetime=lifetime)
        assert store is not None
        refusal: BaseException | None = None
        try:
            await factories.role_factories(cfg, (role,))[role](lifetime)
        except Exception as exc:
            refusal = exc
    assert constructed == []
    assert isinstance(refusal, RoleConfigError)
    assert refusal.reason == "platform_backend_missing"
