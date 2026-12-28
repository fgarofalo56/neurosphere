"""``compose_app``: the settings-driven production composition root (PRP-29 item 1, C5).

``create_app`` stays a bare application (``openapi_export`` and the route tests use it);
``neurosphere_api.main.create`` calls :func:`compose_app` on it. Composition:

1. installs the CORS allow-list when ``NS_CORS_ALLOWED_ORIGINS`` is set (a wildcard raises);
2. loads the stored-settings snapshot once (PRP-45, ``admin/system/stored.py``: bounded, env on
   any failure) and publishes it as ``STORED_SETTINGS``, then runs every builder in order
   (``runtime/builders``), recording one status per component, then
   ``verify_route_permissions`` (PRP-06): a route without a declared permission or an
   allowlist entry raises ``InvalidSchemaError`` here, so the app never boots with it;
3. sets ``app.state.health_probes`` to the environment probes plus ``composition`` and
   ``app.state.composition`` to the status registry;
4. wraps the lifespan: at startup, when a Cosmos client was built from settings, ``NS_ENV=local``
   runs ``ensure_local_containers`` on the emulator and every other env only checks that the
   declared containers exist (step ``cosmos_containers``; it never creates anything); then the
   builders' startup hooks run. Off Azure, when the selected backends register a
   ``platform_startup``, its step (for example ``postgres``) runs in the same place and gates
   readiness in the same way; on Azure no such step exists. All of that runs in a BACKGROUND
   task (PRP-51): the step is ``pending`` (blocking ``/readyz``) until it ends, and so is
   ``startup_hooks`` until the last hook ends (issue 706). The lifespan waits at most
   ``STARTUP_GRACE_SECONDS``. At shutdown the task is cancelled, the hooks
   run and the composition's clients close.

It adds no route, so the exported OpenAPI document is unchanged.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any, Final, cast

from fastapi import FastAPI
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.startup import PLATFORM_STARTUP, PlatformStartup

from neurosphere_api.authz.routes import verify_route_permissions
from neurosphere_api.deprecation import install_alias_headers
from neurosphere_api.health.probes import DependencyProbe, classify, probes_for_platform
from neurosphere_api.runtime.backends import select_backends
from neurosphere_api.runtime.backends.azure import ContainerMissingError
from neurosphere_api.runtime.builders import (
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
    CompositionState,
    default_builders,
)
from neurosphere_api.runtime.cors import install_cors
from neurosphere_api.runtime.errors import StartupRefusedError
from neurosphere_api.runtime.overrides import CompositionOverrides, refuse_overrides_outside_local
from neurosphere_api.runtime.readiness import install_readiness
from neurosphere_api.runtime.status import STARTUP_STEPS, ComponentRegistry, is_reason_code

__all__ = [
    "CONTAINER_STEP",
    "CONTAINER_STEP_TIMEOUT_SECONDS",
    "HOOKS_STEP",
    "STARTUP_GRACE_SECONDS",
    "STATE_ATTRIBUTE",
    "compose_app",
]

STATE_ATTRIBUTE: Final = "composition"
CONTAINER_STEP: Final = "cosmos_containers"
HOOKS_STEP: Final = "startup_hooks"
CONTAINER_STEP_TIMEOUT_SECONDS: Final = 60.0
#: How long the lifespan lets the background startup run before accepting traffic. Fast
#: (emulator, fake) steps finish inside it so the first request sees the settled state; a
#: hung step is never waited for beyond this.
STARTUP_GRACE_SECONDS: Final = 0.5

_log = logging.getLogger("neurosphere_api.runtime")


def _cosmos_from_settings(state: CompositionState) -> Any:
    account = state.store_settings().cosmos_account
    return create_cosmos_client(state.settings, lifetime=state.lifetime, account=account)


def _claim(state: CompositionState, builders: Sequence[BuilderSpec]) -> None:
    for spec in builders:
        for name in spec.components:
            if not state.registry.is_known(name):
                raise ValueError(f"builder {spec.name} claims unknown component {name}")
            if name in state.owners:
                owner = state.owners[name]
                raise ValueError(f"component {name} claimed by {owner} and {spec.name}")
            state.owners[name] = spec.name


def _run_builders(state: CompositionState, builders: Sequence[BuilderSpec]) -> None:
    _claim(state, builders)
    registry = state.registry
    for spec in builders:
        try:
            spec.build(BuildContext(state, spec))
        except StartupRefusedError:
            raise  # a refusal is a hard stop, never a degraded component
        except Exception as exc:
            _log.error("builder %s raised %s", spec.name, type(exc).__name__)
            for name in spec.components:
                if not registry.reported(name):
                    registry.failed(name, "build_error")
        for name in spec.components:
            if not registry.reported(name):
                registry.not_built(name)


async def _container_step(state: CompositionState) -> None:
    # The Azure provider creates the registry containers on the local emulator and, elsewhere,
    # only verifies they exist (infrastructure creates them).
    azure = state.get_backends().azure
    if azure is None or not azure.provisions:
        return  # no settings-built client: nothing to provision or verify
    registry = state.registry
    try:
        database = state.store_settings().database
        async with asyncio.timeout(CONTAINER_STEP_TIMEOUT_SECONDS):
            await azure.prepare_containers(state.settings, database)
    except ComponentUnavailableError as exc:
        registry.failed(CONTAINER_STEP, exc.reason)
    except ContainerMissingError:
        registry.failed(CONTAINER_STEP, "container_missing")
    except Exception as exc:
        registry.failed(CONTAINER_STEP, classify(exc))
        _log.warning("cosmos container step failed: %s", type(exc).__name__)
    else:
        registry.ok(CONTAINER_STEP)


def _container_step_will_run(state: CompositionState) -> bool:
    azure = state.get_backends().azure
    return azure is not None and azure.provisions


def _platform_startup(state: CompositionState) -> PlatformStartup | None:
    """The selected backends' own startup step; ``None`` on Azure and without an adapter."""
    backends = state.get_backends()
    if backends.azure is not None or not backends.supports(PLATFORM_STARTUP):
        return None
    built = backends.create(PLATFORM_STARTUP, state.backend_context({}))
    return cast(PlatformStartup, built)


async def _platform_step(state: CompositionState, platform: PlatformStartup) -> None:
    registry = state.registry
    try:
        async with asyncio.timeout(CONTAINER_STEP_TIMEOUT_SECONDS):
            await platform.prepare()
    except PortUnavailableError as exc:
        # The registry refuses anything but a reason code, which would leave the step pending.
        reason = exc.reason if exc.reason and is_reason_code(exc.reason) else "unavailable"
        registry.failed(platform.step, reason)
        _log.warning("platform startup step %s failed: %s", platform.step, reason)
    except Exception as exc:
        registry.failed(platform.step, classify(exc))
        _log.warning("platform startup step %s failed: %s", platform.step, type(exc).__name__)
    else:
        registry.ok(platform.step)


async def _run_startup(state: CompositionState, platform: PlatformStartup | None) -> None:
    await _container_step(state)
    if platform is not None:
        await _platform_step(state, platform)
    registry = state.registry
    for builder_name, hook in state.startup:
        try:
            await hook()
        except Exception as exc:
            _log.error("startup hook of %s raised %s", builder_name, type(exc).__name__)
            for component, owner in sorted(state.owners.items()):
                if owner == builder_name and registry.get(component).state == "ok":
                    registry.failed(component, "startup_failed")
    # A hook that raised is reported on its own components; the step only says "all have run".
    registry.ok(HOOKS_STEP)


def _wrap_lifespan(app: FastAPI, state: CompositionState, platform: PlatformStartup | None) -> None:
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[Any]:
        try:
            if _container_step_will_run(state):
                # PRP-51: the verify runs in the background; readiness is blocked (pending)
                # from the first request, liveness never waits for it.
                state.registry.pending(CONTAINER_STEP)
            if platform is not None:
                state.registry.pending(platform.step)
            if state.startup:
                state.registry.pending(HOOKS_STEP)
            task = asyncio.create_task(_run_startup(state, platform), name="ns-composition-startup")
            try:
                await asyncio.wait({task}, timeout=STARTUP_GRACE_SECONDS)
                async with original(application) as inner:
                    yield inner
            finally:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        finally:
            for hook in reversed(state.shutdown):
                try:
                    await hook()
                except Exception as exc:
                    _log.warning("shutdown hook raised %s", type(exc).__name__)
            await state.lifetime.aclose()

    app.router.lifespan_context = lifespan


def compose_app(
    app: FastAPI,
    settings: Settings,
    overrides: CompositionOverrides | None = None,
    *,
    builders: Sequence[BuilderSpec] | None = None,
    environ: Mapping[str, str] | None = None,
    env_probes: Sequence[DependencyProbe] | None = None,
) -> ComponentRegistry:
    """Compose ``app`` from settings and return the component status registry.

    ``overrides``, ``builders`` and ``env_probes`` are for tests only (``main.create`` passes
    none of them). ``environ`` feeds the environment readiness probes (default ``os.environ``);
    the settings classes read the process environment themselves.
    """
    refuse_overrides_outside_local(settings, overrides)
    env = dict(os.environ if environ is None else environ)
    install_cors(app)
    install_alias_headers(app)
    state = CompositionState(
        app=app,
        settings=settings,
        overrides=overrides or CompositionOverrides(),
        registry=ComponentRegistry(),
        environ=env,
        lifetime=ClientLifetime(),
        backends=select_backends(settings, overrides),
    )
    platform = _platform_startup(state)
    if platform is not None:
        # Before any builder reports: the platform's step is declared next to the fixed ones.
        state.registry = ComponentRegistry(steps=(*STARTUP_STEPS, platform.step))
    registry = state.registry
    state.cosmos_factory = lambda: _cosmos_from_settings(state)
    # PRP-45: the ONE network read before the builders (bounded; env on any failure, A5).
    # Imported here: ``admin.system.stored`` imports ``runtime.builders`` (import cycle).
    from neurosphere_api.admin.system.stored import STORED_SETTINGS, snapshot_for_composition

    stored = snapshot_for_composition(settings, overrides)
    state.shared[STORED_SETTINGS.name] = stored
    if stored.status != "loaded":
        _log.info("stored settings %s: builders use env", stored.status)
    _run_builders(state, tuple(default_builders() if builders is None else builders))
    # Every route (including builder-appended ones such as ``/mcp`` and WebSocket routes) is now
    # mounted and ``configure_authz`` has installed the allowlist: an undeclared route fails boot.
    verify_route_permissions(app)
    setattr(app.state, STATE_ATTRIBUTE, registry)
    probes = (
        probes_for_platform(settings.platform, env) if env_probes is None else tuple(env_probes)
    )
    install_readiness(app, registry, probes)
    _wrap_lifespan(app, state, platform)
    for status in registry.blocking():
        _log.info("composition: %s is %s", status.name, status.code)
    return registry
