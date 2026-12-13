"""PRP-89 item 6: the ``platform_startup`` step of a non-Azure target, over a fake adapter."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any

import neurosphere_core.platform.registry as registry_module
import pytest
from fastapi.testclient import TestClient
from neurosphere_api.app import create_app
from neurosphere_api.runtime import compose as compose_module
from neurosphere_api.runtime import compose_app
from neurosphere_api.runtime.backends import ApiBackendRegistry, select_backends
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec
from neurosphere_api.runtime.status import STARTUP_STEPS, ComponentRegistry
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InternalError
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.startup import PLATFORM_STARTUP

STEP = "fakestore"
Prepare = Callable[[], Awaitable[None]]


class _Startup:
    step = STEP

    def __init__(self, prepare: Prepare) -> None:
        self._prepare = prepare

    async def prepare(self) -> None:
        await self._prepare()


def _install(monkeypatch: pytest.MonkeyPatch, prepare: Prepare, *targets: DeploymentTarget) -> None:
    """An adapter package whose only registration is the startup step."""

    def register(registry: ApiBackendRegistry) -> None:
        for target in targets or (DeploymentTarget.KUBERNETES,):
            registry.register(target, PLATFORM_STARTUP, lambda ctx: _Startup(prepare))

    entry = SimpleNamespace(name="fake", load=lambda: register)
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [entry])


def _compose(
    target: DeploymentTarget, *builders: BuilderSpec
) -> tuple[TestClient, ComponentRegistry]:
    settings = Settings(env="local", platform=target)
    app = create_app(settings)
    registry = compose_app(app, settings, builders=builders, env_probes=())
    return TestClient(app), registry


def _details(client: TestClient) -> dict[str, str]:
    dependencies: dict[str, str] = client.get("/readyz").json()["dependencies"]
    return dependencies


def _settled(client: TestClient) -> dict[str, str]:
    pending = f"composition.{STEP}.pending"
    deadline = time.monotonic() + 10
    details = _details(client)
    while pending in details and time.monotonic() < deadline:
        time.sleep(0.02)
        details = _details(client)
    return details


def test_a_successful_step_is_ok_and_runs_before_the_startup_hooks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[str] = []

    async def prepare() -> None:
        order.append("step")

    async def hook() -> None:
        order.append("hook")

    _install(monkeypatch, prepare)
    client, registry = _compose(
        DeploymentTarget.KUBERNETES, BuilderSpec("t", (), lambda ctx: ctx.on_startup(hook))
    )
    assert order == []  # nothing runs at composition time
    assert [s.name for s in registry.snapshot() if s.step] == [*STARTUP_STEPS, STEP]
    with client:
        details = _settled(client)
    assert order == ["step", "hook"]
    assert registry.get(STEP).state == "ok"
    assert not [name for name in details if STEP in name]


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (PortUnavailableError("fakestore_schema_drift", "secret-text"), "fakestore_schema_drift"),
        (PortUnavailableError("Not a code: secret-text", "x"), "unavailable"),
        (PortUnavailableError("", "secret-text"), "unavailable"),
        (InternalError("secret-text", reason="other"), "unavailable"),
        (ConnectionRefusedError("secret-text"), "connection_refused"),
    ],
)
def test_a_failed_step_blocks_readiness_with_its_reason_only(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
    code: str,
) -> None:
    async def prepare() -> None:
        raise failure

    _install(monkeypatch, prepare)
    client, registry = _compose(DeploymentTarget.KUBERNETES)
    with client:
        details = _settled(client)
        status = client.get("/readyz").status_code
        assert client.get("/healthz").status_code == 200
    assert status == 503
    assert details[f"composition.{STEP}.{code}"] == "unavailable"
    assert registry.get(STEP).blocks_readiness
    assert "secret-text" not in f"{details} {caplog.text}"


def test_a_hung_step_is_pending_then_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    async def prepare() -> None:
        await asyncio.Event().wait()

    _install(monkeypatch, prepare)
    monkeypatch.setattr(compose_module, "STARTUP_GRACE_SECONDS", 0.05)
    monkeypatch.setattr(compose_module, "CONTAINER_STEP_TIMEOUT_SECONDS", 1.0)
    client, registry = _compose(DeploymentTarget.KUBERNETES)
    with client:
        assert _details(client)[f"composition.{STEP}.pending"] == "unavailable"
        assert client.get("/healthz").status_code == 200
        details = _settled(client)
    assert details[f"composition.{STEP}.timeout"] == "unavailable"
    assert registry.get(STEP).reason == "timeout"


def test_shutdown_cancels_a_hung_step(monkeypatch: pytest.MonkeyPatch) -> None:
    ended: list[str] = []

    async def prepare() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            ended.append("cancelled")

    _install(monkeypatch, prepare)
    monkeypatch.setattr(compose_module, "STARTUP_GRACE_SECONDS", 0.05)
    client, _registry = _compose(DeploymentTarget.KUBERNETES)
    with client:
        assert ended == []
    assert ended == ["cancelled"]


def test_builders_report_to_the_registry_that_declares_the_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def prepare() -> None:
        return None

    def build(ctx: BuildContext) -> None:
        ctx.ok("authz")

    _install(monkeypatch, prepare)
    _client, registry = _compose(DeploymentTarget.KUBERNETES, BuilderSpec("t", ("authz",), build))
    assert registry.get("authz").state == "ok"
    assert registry.get(STEP).step


def test_another_targets_step_is_not_declared(monkeypatch: pytest.MonkeyPatch) -> None:
    async def prepare() -> None:
        raise AssertionError("must not run")

    _install(monkeypatch, prepare, DeploymentTarget.AWS)
    client, registry = _compose(DeploymentTarget.KUBERNETES)
    with client:
        details = _details(client)
    assert [s.name for s in registry.snapshot() if s.step] == list(STARTUP_STEPS)
    assert not [name for name in details if STEP in name]


def test_azure_never_gets_a_platform_step(monkeypatch: pytest.MonkeyPatch) -> None:
    def loaded(**_kwargs: Any) -> Any:
        raise AssertionError("entry points must not load on Azure")

    monkeypatch.setattr(registry_module, "entry_points", loaded)
    assert not select_backends(Settings(env="local")).supports(PLATFORM_STARTUP)
    _client, registry = _compose(DeploymentTarget.AZURE)
    assert [s.name for s in registry.snapshot() if s.step] == list(STARTUP_STEPS)
