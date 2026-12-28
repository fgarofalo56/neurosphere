"""PRP-88 item 6b (clarification 15): a configured role with no platform backend ends the process.

``capability_unavailable`` / ``platform_backend_missing`` is logged and the process exits
non-zero, so a worker is never half-running. Any other ``RoleConfigError`` keeps its behaviour:
that role failed once, the process stays up. The Azure path is unaffected.
"""

from __future__ import annotations

import asyncio
import logging
import socket

import pytest
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform import registry as registry_module
from neurosphere_workers.runtime import __main__ as runtime_main
from neurosphere_workers.runtime.factories import BUILDERS, RoleBuilder, RuntimeConfig
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings
from neurosphere_workers.runtime.supervisor import RoleRunnable

NON_AZURE = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _config(platform: DeploymentTarget) -> RuntimeConfig:
    return RuntimeConfig(
        Settings(env="local", platform=platform),
        WorkerSettings(health_port=_free_port()),
        StoreSettings(),
        AuthSettings(customer_id="synthco"),  # type: ignore[arg-type]
    )


class _Steady:
    """A role that runs until asked to stop."""

    def __init__(self) -> None:
        self._stop = asyncio.Event()
        self.stopped = False

    async def run(self) -> None:
        await self._stop.wait()
        self.stopped = True

    def request_shutdown(self) -> None:
        self._stop.set()


@pytest.mark.parametrize("target", NON_AZURE)
async def test_a_role_without_a_backend_ends_the_process_non_zero(
    target: DeploymentTarget,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [])  # no adapter
    steady = _Steady()

    async def build_steady(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
        return steady

    builders: dict[str, RoleBuilder] = {
        "ingestion": BUILDERS["ingestion"],
        "projections": build_steady,
    }
    with caplog.at_level(logging.INFO):
        code = await asyncio.wait_for(
            runtime_main.run_roles(
                ("projections", "ingestion"),  # the healthy role starts first
                _config(target),
                builders=builders,
                handle_signals=False,
            ),
            timeout=30,
        )
    assert code == runtime_main.EXIT_BACKEND_MISSING != 0
    assert steady.stopped  # the healthy role was drained, never left half-running
    lines = [r for r in caplog.records if getattr(r, "code", None) == "capability_unavailable"]
    assert {getattr(r, "event", None) for r in lines} == {
        "worker.role_config",
        "worker.platform_backend_missing",
    }
    assert all(getattr(r, "reason", None) == "platform_backend_missing" for r in lines)
    role_line = next(r for r in lines if r.__dict__["event"] == "worker.role_config")
    assert role_line.__dict__["role"] == "ingestion"


def test_main_returns_non_zero_for_a_refused_role(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_PLATFORM", "aws")
    monkeypatch.setenv("NS_WORKER_HEALTH_PORT", str(_free_port()))
    monkeypatch.setenv("NS_CUSTOMER_ID", "synthco")

    class _Telemetry:
        def shutdown(self) -> None:
            return None

    monkeypatch.setattr(runtime_main, "build_telemetry", lambda *_a, **_k: _Telemetry())
    with caplog.at_level(logging.INFO):
        code = runtime_main.main("ingestion")
    assert code == runtime_main.EXIT_BACKEND_MISSING
    assert any(getattr(r, "code", None) == "capability_unavailable" for r in caplog.records)


async def test_another_config_error_keeps_the_process_up() -> None:
    steady = _Steady()
    stop = asyncio.Event()

    async def build_bad(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
        raise RoleConfigError("some_other_setting_missing")

    async def build_steady(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
        return steady

    task = asyncio.create_task(
        runtime_main.run_roles(
            ("ingestion", "projections"),
            _config(DeploymentTarget.AZURE),
            builders={"ingestion": build_bad, "projections": build_steady},
            handle_signals=False,
            stop=stop,
        )
    )
    await asyncio.sleep(0.3)
    assert not task.done()  # the process is still up with one role failed
    stop.set()
    assert await asyncio.wait_for(task, timeout=30) == 0
    assert steady.stopped
