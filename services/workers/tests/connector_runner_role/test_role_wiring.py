"""The ``connector_runner`` role builder over a fake provider (PRP-117 item 3).

No Azure, no Docker, no network: ``select_worker_backends`` is replaced by a fake that serves the
in-memory twins, so the real builder code (platform check, settings, port wiring, worker id,
shutdown) runs. The ``estate_stores`` Azure implementation is another work item.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_connector import RunContext, RunResult
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_workers.connector_runner import build as build_module
from neurosphere_workers.connector_runner import context as context_module
from neurosphere_workers.connector_runner.build import build_connector_runner, new_worker_id
from neurosphere_workers.connector_runner.discovery import (
    DescriptorDiscovery,
    discover_descriptors,
)
from neurosphere_workers.connector_runner.runner import ConnectorRunner
from neurosphere_workers.runtime import ROLE_NAMES, parse_roles
from neurosphere_workers.runtime.backends import WorkerPortName
from neurosphere_workers.runtime.factories import BUILDERS, RuntimeConfig
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings

from .connector_runner_support import CUSTOMER, World, make_config, make_descriptor

ACTOR = f"commercial:{CUSTOMER}:entra:person:p-" + "0c" * 32
CREDENTIAL = CredentialReference(
    kind="key_vault_secret",
    secret_uri="https://kv-fake.vault.azure.net/secrets/x",  # noqa: S106
)
SUPPORTED = frozenset(
    {
        WorkerPortName.documents,
        WorkerPortName.estate_stores,
        WorkerPortName.azure_workload_identity,
    }
)


class _Database:
    pass


class _Cosmos:
    def get_database_client(self, _name: str) -> _Database:
        return _Database()


class FakeBackends:
    """The slice of ``WorkerBackends`` the builder uses, serving the in-memory twins."""

    def __init__(self, world: World, supported: frozenset[WorkerPortName] = SUPPORTED) -> None:
        self.world = world
        self.supported = supported
        self.requested: list[WorkerPortName] = []

    def supports(self, port: Any) -> bool:
        return port in self.supported

    async def aport(self, name: Any, settings: Any, **options: Any) -> Any:
        self.requested.append(name)
        return _Cosmos()

    def port(self, name: Any, settings: Any, **options: Any) -> Any:
        self.requested.append(name)
        if name is WorkerPortName.catalog_store:
            return self.world.catalog
        if name is WorkerPortName.audit_chain:
            return self.world.audit_store
        if name is WorkerPortName.estate_stores:
            return self.world.leases, self.world.statuses, self.world.usage
        raise AssertionError(f"unexpected port {name}")


class Rig:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.world = World()
        self.repo = InMemoryAdminConfigRepository(cloud="commercial")
        self.backends = FakeBackends(self.world)
        self.runners: list[ConnectorRunner] = []
        self.extra: dict[str, Any] = {}
        rig = self

        class SpyRunner(ConnectorRunner):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__(**kwargs)
                rig.runners.append(self)

        class Repos:
            @staticmethod
            def from_client(_client: Any, **_kwargs: Any) -> InMemoryAdminConfigRepository:
                return rig.repo

        monkeypatch.setattr(build_module, "select_worker_backends", lambda _settings: rig.backends)
        monkeypatch.setattr(build_module, "ConnectorRunner", SpyRunner)
        monkeypatch.setattr(build_module, "CosmosAdminConfigRepository", Repos)
        monkeypatch.setattr(build_module, "discover_descriptors", self._descriptors)

    def _descriptors(self) -> DescriptorDiscovery:
        real = discover_descriptors()
        return DescriptorDiscovery(found={**real.found, **self.extra}, refused=real.refused)

    def config(self) -> RuntimeConfig:
        return RuntimeConfig(
            Settings(env="local"),
            WorkerSettings(),
            StoreSettings(),
            AuthSettings(customer_id=CUSTOMER),  # type: ignore[arg-type]
        )

    async def store(self, kind: str, connector_id: str, *, enabled: bool = True) -> None:
        config = make_config(kind, connector_id, enabled=enabled).model_copy(
            update={"credential": CREDENTIAL}
        )
        await self.repo.create(CUSTOMER, "connector_config", connector_id, config, updated_by=ACTOR)

    async def build(self, lifetime: ClientLifetime) -> ConnectorRunner:
        await build_connector_runner(self.config(), lifetime)
        return self.runners[-1]


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    for name in ("NS_API_BASE_URL", "NS_WORKER_CONNECTOR_RUNNER_API_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    yield Rig(monkeypatch)


async def _settle(runner: ConnectorRunner) -> None:
    await runner.tick()
    await runner.drain()


# -- the role table ---


def test_the_role_is_registered_and_part_of_all() -> None:
    assert "connector_runner" in ROLE_NAMES
    assert parse_roles("connector_runner") == ("connector_runner",)
    assert "connector_runner" in parse_roles("all")
    assert "connector_runner" in BUILDERS


async def test_the_role_table_delegates_to_the_runner_builder_lazily(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # factories imports the builder inside a wrapper (CodeQL cyclic-import rule): the table entry
    # is the wrapper, and calling it reaches connector_runner.build.build_connector_runner.
    calls: list[tuple[object, object]] = []
    sentinel = object()

    async def fake(cfg: Any, lifetime: Any) -> Any:
        calls.append((cfg, lifetime))
        return sentinel

    monkeypatch.setattr(build_module, "build_connector_runner", fake)
    cfg, lifetime = object(), object()
    assert await BUILDERS["connector_runner"](cfg, lifetime) is sentinel  # type: ignore[arg-type]
    assert calls == [(cfg, lifetime)]


# -- idle ---


async def test_with_no_stored_estate_config_the_role_idles_with_one_log_line(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def no_vendor_client(*_a: object, **_k: object) -> object:
        raise AssertionError("no vendor client may be built while idle")

    monkeypatch.setattr(context_module, "build_http_client", no_vendor_client)
    monkeypatch.setattr(build_module._SharedHttp, "client", no_vendor_client)
    # a stored config of a kind with its own role is not an estate config
    await rig.store("gateway_poll", "gw-main")
    async with ClientLifetime() as lifetime:
        runner = await rig.build(lifetime)
        with caplog.at_level(logging.INFO, logger="neurosphere.workers.connector_runner"):
            await _settle(runner)
            await _settle(runner)
            await _settle(runner)
    idle = [r for r in caplog.records if getattr(r, "event", "") == "worker.connector_runner_idle"]
    failed = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(idle) == 1 and idle[0].levelno == logging.INFO
    assert failed == []
    assert list(await rig.world.statuses.list(CUSTOMER)) == []


async def test_a_disabled_estate_config_also_idles(rig: Rig) -> None:
    await rig.store("openai_enterprise", "oai-main", enabled=False)
    async with ClientLifetime() as lifetime:
        runner = await rig.build(lifetime)
        await _settle(runner)
    assert list(await rig.world.statuses.list(CUSTOMER)) == []


async def test_a_config_store_outage_is_not_a_failure_and_not_idle(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    rig.repo.fail_with(RuntimeError("store down"))
    async with ClientLifetime() as lifetime:
        runner = await rig.build(lifetime)
        with caplog.at_level(logging.INFO, logger="neurosphere.workers.connector_runner"):
            await _settle(runner)
    events = [getattr(r, "event", "") for r in caplog.records]
    assert "worker.connector_runner_idle" not in events
    assert events.count("worker.connector_runner_store") == 1
    assert "store down" not in caplog.text


# -- what runs ---


async def test_not_built_configs_get_a_status_and_no_vendor_call(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_vendor_client(*_a: object, **_k: object) -> object:
        raise AssertionError("a not_built kind must never reach a vendor client")

    monkeypatch.setattr(context_module, "build_http_client", no_vendor_client)
    await rig.store("openai_enterprise", "oai-main")
    await rig.store("cursor", "cursor-main")
    async with ClientLifetime() as lifetime:
        runner = await rig.build(lifetime)
        await _settle(runner)
    statuses = {s.config_id: s for s in await rig.world.statuses.list(CUSTOMER)}
    assert set(statuses) == {"oai-main", "cursor-main"}
    for status in statuses.values():
        assert (status.state, status.reason) == ("not_built", "not_built")
        assert status.last_success_at is None


async def test_an_unknown_kind_is_recorded_and_the_other_configs_keep_running(
    rig: Rig,
) -> None:
    calls: list[str] = []

    async def collect(ctx: RunContext) -> RunResult:
        calls.append(ctx.config.connector_id.root)
        return RunResult()

    rig.extra["cursor"] = make_descriptor(kind="cursor", collect=collect)
    await rig.store("generic", "generic-main")  # no installed descriptor for this kind
    await rig.store("cursor", "cursor-main")
    async with ClientLifetime() as lifetime:
        runner = await rig.build(lifetime)
        await _settle(runner)
    statuses = {s.config_id: s for s in await rig.world.statuses.list(CUSTOMER)}
    assert statuses["generic-main"].reason == "connector_not_installed"
    assert calls == ["cursor-main"]
    assert statuses["cursor-main"].state == "healthy"


# -- platform refusal ---


@pytest.mark.parametrize("missing", [WorkerPortName.documents, WorkerPortName.estate_stores])
async def test_a_platform_without_the_stores_refuses_before_building_anything(
    rig: Rig, missing: WorkerPortName
) -> None:
    rig.backends.supported = SUPPORTED - {missing}
    async with ClientLifetime() as lifetime:
        with pytest.raises(PortUnavailableError) as info:
            await build_connector_runner(rig.config(), lifetime)
    assert info.value.reason == "platform_backend_missing"
    assert rig.backends.requested == []
    assert rig.runners == []


# -- the worker id ---


async def test_two_builders_in_one_process_get_different_worker_ids(rig: Rig) -> None:
    async with ClientLifetime() as lifetime:
        first = await rig.build(lifetime)
        second = await rig.build(lifetime)
    assert first._worker_id != second._worker_id  # type: ignore[attr-defined]


def test_the_worker_id_differs_even_with_the_same_host_and_process_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(build_module.socket, "gethostname", lambda: "same-host")
    monkeypatch.setattr(build_module.os, "getpid", lambda: 4242)
    ids = {new_worker_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(re.fullmatch(r"cr-same-host-4242-[0-9a-f]{12}", i) for i in ids)


def test_the_worker_id_is_a_valid_lease_holder_for_any_host_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(build_module.socket, "gethostname", lambda: "Host Name/with:odd chars" * 20)
    holder = new_worker_id()
    assert 1 <= len(holder) <= 128
    assert re.fullmatch(r"[A-Za-z0-9._-]+", holder)


# -- settings ---


async def test_the_ingest_poster_needs_the_api_base_url(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with ClientLifetime() as lifetime:
        assert (await rig.build(lifetime))._ports.poster_factory is None  # type: ignore[attr-defined]
        monkeypatch.setenv("NS_API_BASE_URL", "http://api.example.test")
        runner = await rig.build(lifetime)
        factory = runner._ports.poster_factory  # type: ignore[attr-defined]
        assert factory is not None
        poster = factory("producer-1", "not-a-real-secret")
        assert "not-a-real-secret" not in repr(poster)


async def test_the_runner_own_variable_wins_over_the_shared_one(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from neurosphere_workers.connector_runner import RunnerSettings

    monkeypatch.setenv("NS_API_BASE_URL", "http://shared.example.test")
    assert RunnerSettings().api_base_url == "http://shared.example.test"
    monkeypatch.setenv("NS_WORKER_CONNECTOR_RUNNER_API_BASE_URL", "http://own.example.test")
    assert RunnerSettings().api_base_url == "http://own.example.test"
    monkeypatch.setenv("NS_WORKER_CONNECTOR_RUNNER_API_BASE_URL", "  ")
    monkeypatch.delenv("NS_API_BASE_URL")
    assert RunnerSettings().api_base_url is None
    assert rig  # the fixture only clears the environment


# -- shutdown ---


async def test_closing_the_lifetime_cancels_runs_in_flight_and_releases_their_leases(
    rig: Rig,
) -> None:
    started = asyncio.Event()
    never = asyncio.Event()

    async def collect(_ctx: RunContext) -> RunResult:
        started.set()
        await never.wait()
        return RunResult()

    rig.extra["cursor"] = make_descriptor(kind="cursor", collect=collect)
    await rig.store("cursor", "cursor-main")
    lifetime = ClientLifetime()
    runner = await rig.build(lifetime)
    await runner.tick()
    await asyncio.wait_for(started.wait(), 5)
    assert runner.in_flight == 1
    now = datetime.now(UTC)
    assert (
        await rig.world.leases.acquire(
            CUSTOMER, "cursor-main", "someone-else", now=now, ttl=timedelta(seconds=30)
        )
        is None
    )
    await lifetime.aclose()
    assert runner.in_flight == 0
    taken = await rig.world.leases.acquire(
        CUSTOMER, "cursor-main", "someone-else", now=datetime.now(UTC), ttl=timedelta(seconds=30)
    )
    assert taken is not None
