"""Issue 540: a config store that cannot be read is not "no stored config" (fakes, no network)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.errors import DependencyTransientError
from neurosphere_workers.connector_config import (
    ConnectorIdle,
    ConnectorStoreUnavailableError,
    load_stored_config,
    loader,
    resolve,
    resolve_azure_monitor_ai_settings,
    resolve_billing_export_settings,
    resolve_foundry_discovery_settings,
    resolve_gateway_poll_settings,
)
from neurosphere_workers.runtime import backends_azure
from neurosphere_workers.runtime import factories as f
from neurosphere_workers.runtime.backoff import BackoffPolicy
from neurosphere_workers.runtime.supervisor import RoleSupervisor

from .support import (
    CUSTOMER,
    ENV_NAMES,
    FakeReader,
    gateway,
    repo,
    runtime_config,
    store,
)

_RESOLVERS = [
    resolve_gateway_poll_settings,
    resolve_azure_monitor_ai_settings,
    resolve_foundry_discovery_settings,
    resolve_billing_export_settings,
]


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    seen: list[float] = []

    async def sleep(seconds: float) -> None:
        seen.append(seconds)

    monkeypatch.setattr(resolve, "retry_sleep", sleep)
    return seen


def _down_for(repository: InMemoryAdminConfigRepository, failures: int) -> list[int]:
    """Make the first ``failures`` reads fail; returns the running read count."""
    reads = [0]
    real = repository.list_by_kind

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        reads[0] += 1
        if reads[0] <= failures:
            raise DependencyTransientError(reason="admin_config_unavailable")
        return await real(*args, **kwargs)

    repository.list_by_kind = flaky  # type: ignore[method-assign]
    return reads


async def test_store_down_then_up_is_read_within_the_budget(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    monkeypatch.setattr(resolve, "build_reader", lambda cloud, *, client_id, timeout: FakeReader())
    repository = repo()
    await store(repository, gateway(interval_seconds=600))
    reads = _down_for(repository, 2)
    async with ClientLifetime() as lifetime:
        settings = await resolve_gateway_poll_settings(
            runtime_config(), lifetime, repository=repository
        )
    assert not isinstance(settings, ConnectorIdle)
    assert settings.interval_seconds == 600
    assert reads[0] == 3 and waits == [1.0, 2.0]


@pytest.mark.parametrize("resolver", _RESOLVERS)
async def test_store_down_without_env_settings_is_a_transient_error(
    resolver: Callable[..., Awaitable[object]],
    waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    repository = repo()
    repository.fail_with(RuntimeError("down: https://secret-host"))
    with caplog.at_level(logging.INFO):
        async with ClientLifetime() as lifetime:
            with pytest.raises(ConnectorStoreUnavailableError) as caught:
                await resolver(runtime_config(), lifetime, repository=repository)
    assert waits == [1.0, 2.0, 4.0]
    assert caught.value.reason == "connector_config_store_unavailable"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    assert "secret-host" not in caplog.text


async def test_store_down_with_source_store_ignores_env_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_WORKER_CONNECTOR_CONFIG_SOURCE", "store")
    monkeypatch.setenv("NS_GATEWAY_POLL_DOMAIN_IDS", "env-domain")
    repository = repo()
    repository.fail_with(RuntimeError("down"))
    async with ClientLifetime() as lifetime:
        with pytest.raises(ConnectorStoreUnavailableError):
            await resolve_gateway_poll_settings(runtime_config(), lifetime, repository=repository)


@pytest.mark.parametrize(
    "error",
    [
        DependencyTransientError(reason="admin_config_document_invalid", upstream_invalid=True),
        DependencyTransientError(reason="admin_config_unavailable"),
    ],
    ids=["invalid_row", "missing_container"],
)
async def test_errors_a_retry_cannot_fix_read_as_no_stored_config(
    error: DependencyTransientError, waits: list[float]
) -> None:
    if error.reason == "admin_config_unavailable":
        cause = RuntimeError("not found")
        cause.status_code = 404  # type: ignore[attr-defined]
        error.__cause__ = cause
    repository = repo()
    repository.fail_with(error)
    found = await load_stored_config(repository, CUSTOMER, "gateway_poll", timeout_seconds=1)
    assert found is None and waits == []


# -- supervised roles ----------------------------------------------------------------------


class _Forever:
    def __init__(self) -> None:
        self._stop = asyncio.Event()

    async def run(self) -> None:
        await self._stop.wait()

    def request_shutdown(self) -> None:
        self._stop.set()


class _Stub:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.tick = None


class _GatewayStore:
    @staticmethod
    def from_client(*_: Any, **__: Any) -> object:
        return object()


async def _until(condition: Callable[[], bool]) -> None:
    """Poll the supervisor snapshot (it has no event to wait on), bounded at 5 s."""
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.005)


async def test_role_recovers_without_a_restart_while_others_keep_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _cosmos(*_: Any) -> object:
        return object()

    async def _create(*_: Any) -> None:
        return None

    idle_records: list[str] = []
    monkeypatch.setattr(f, "_cosmos", _cosmos)
    monkeypatch.setattr(f, "_database", lambda *_: object())
    monkeypatch.setattr(backends_azure, "create_gateway_container", _create)
    monkeypatch.setattr(backends_azure, "CosmosGatewayStore", _GatewayStore)
    monkeypatch.setattr(f, "GatewayPoller", _Stub)
    monkeypatch.setattr(f, "IngestClient", _Stub)
    monkeypatch.setattr(f, "_tick_role", lambda *_: _Forever())
    monkeypatch.setattr(f, "idle_recording", lambda kind, *a, **k: idle_records.append(kind))
    monkeypatch.setattr(resolve, "build_reader", lambda cloud, *, client_id, timeout: FakeReader())
    repository = repo()
    await store(repository, gateway())
    repository.fail_with(RuntimeError("down"))
    monkeypatch.setattr(loader, "open_repository", lambda cfg, lifetime: repository)

    async def healthy(cfg: f.RuntimeConfig, lifetime: ClientLifetime) -> _Forever:
        return _Forever()

    supervisor = RoleSupervisor(
        f.role_factories(
            runtime_config(),
            ("projections", "gateway_poll"),
            {"projections": healthy, "gateway_poll": f.build_gateway_poll},
        ),
        policy=BackoffPolicy(base_delay_seconds=0.01, max_delay_seconds=0.02),
    )

    def entry(name: str) -> dict[str, Any]:
        return next(e for e in supervisor.snapshot() if e["name"] == name)

    task = asyncio.create_task(supervisor.run())
    try:
        await _until(lambda: entry("gateway_poll")["restarts"] >= 1)
        assert entry("gateway_poll")["reason"] == "ConnectorStoreUnavailableError"
        assert entry("gateway_poll")["live"]
        assert entry("projections")["state"] == "running"
        assert entry("projections")["restarts"] == 0

        repository.fail_with(None)
        await _until(lambda: entry("gateway_poll")["state"] == "running")
        assert idle_records == []  # never recorded as not_configured
    finally:
        supervisor.request_shutdown()
        await task
