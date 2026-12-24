"""Composition helpers of the north-star acceptance test (PRP-109 item 4).

Everything here is test scaffolding over the shipped public paths: the composed API (``create_app``
+ ``configure_ingest_from_settings`` + ``compose_app``; only the token validator is a stand-in),
the worker roles in this process behind the real ``RoleSupervisor``, an in-process instance of the
north-star sink, and ``PrincipalPolicy`` documents written into the SAME Cosmos policy container the
API and the workers both read (so the API and the workers' permission rechecks agree).
Synthetic data only; every identifier is generated at run time.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx
from fastapi import FastAPI
from integration.workers_runtime.support import WORKER_OBJECT_ID
from neurosphere_api.app import create_app
from neurosphere_api.ingest import IngestSettings
from neurosphere_api.ingest.bootstrap import configure_ingest_from_settings
from neurosphere_api.runtime import CompositionOverrides, compose_app
from neurosphere_api.runtime.pseudonym import local_dev_pseudonym_key
from neurosphere_core.admin import CosmosAdminConfigRepository
from neurosphere_core.admin.runtime import load_stored_settings
from neurosphere_core.auth.jwt import JwtValidator
from neurosphere_core.auth.jwt.config import normalize_tenant_id
from neurosphere_core.auth.scope import (
    PolicyHead,
    PolicyRoleAssignment,
    PrincipalPolicy,
    PrincipalPseudonymizer,
    Role,
    principal_document_id,
)
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_workers.runtime.factories import RuntimeConfig, role_factories
from neurosphere_workers.runtime.identity import resolve_pseudonym_key
from neurosphere_workers.runtime.supervisor import RoleSupervisor

from sandbox.demo.governance.sink.server import SinkServer, make_server

from ...conftest import real_stack_tenant

CUSTOMER: Final = "synthco"
CLOUD: Final = "commercial"
WAIT_SECONDS: Final = 90.0
POLL_SECONDS: Final = 2.0
Doc = dict[str, Any]


# -- principals -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Who:
    """One stand-in identity: an Entra object id and the roles it holds (``domains`` per role)."""

    name: str
    object_id: str
    roles: tuple[tuple[Role, tuple[str, ...]], ...]

    def principal_id(self, tenant_id: str, *, kind: str = "user") -> str:
        return PrincipalPseudonymizer(local_dev_pseudonym_key()).principal_id(
            cloud=CloudName.COMMERCIAL,
            customer_id=CUSTOMER,
            tenant_id=tenant_id,
            object_id=self.object_id,
            kind=kind,  # type: ignore[arg-type]
        )


def new_object_id() -> str:
    return str(uuid.uuid4())


def principal_policy(
    who: Who, *, tenant_id: str, kind: str = "user", object_id: str | None = None
) -> PrincipalPolicy:
    principal = who.principal_id(tenant_id, kind=kind)
    domains = tuple(dict.fromkeys(d for _, ds in who.roles for d in ds))
    return PrincipalPolicy(
        id=principal_document_id(principal),
        customer_id=CUSTOMER,
        principal_id=principal,
        domain_memberships=domains,
        role_assignments=tuple(
            PolicyRoleAssignment(
                assignment_id=f"ra-{who.name}-{n}",
                role=role,
                domain_ids=ds,
                # Privileged roles are time-bound by policy; the others ignore the stamp.
                expires_at=datetime.now(UTC) + timedelta(hours=2),
                reason="north-star acceptance test",
            )
            for n, (role, ds) in enumerate(who.roles)
        ),
    )


async def write_policies(
    cosmos: Any, cfg: RuntimeConfig, people: Iterable[Who], domain: str, control_domain: str
) -> None:
    """Store every identity's policy and the head the policy cache reads (API and workers)."""
    container = cosmos.get_database_client(cfg.store.database).get_container_client(
        cfg.auth.policy_container
    )
    for who in people:
        policy = principal_policy(who, tenant_id=real_stack_tenant())
        await container.upsert_item(body=policy.model_dump(mode="json"))
    worker_key = resolve_pseudonym_key(cfg.auth, env="local")
    worker = PrincipalPseudonymizer(worker_key).principal_id(
        cloud=CloudName.COMMERCIAL,
        customer_id=CUSTOMER,
        tenant_id=normalize_tenant_id(real_stack_tenant()),
        object_id=WORKER_OBJECT_ID,
        kind="service_principal",
    )
    steward = PrincipalPolicy(
        id=principal_document_id(worker),
        customer_id=CUSTOMER,
        principal_id=worker,
        domain_memberships=(domain, control_domain),
        role_assignments=(
            PolicyRoleAssignment(
                assignment_id="ra-worker",
                role=Role.DOMAIN_STEWARD,
                domain_ids=(domain, control_domain),
            ),
        ),
    )
    await container.upsert_item(body=steward.model_dump(mode="json"))
    head = PolicyHead(customer_id=CUSTOMER, policy_version="ns-north-star-1")
    await container.upsert_item(body=head.model_dump(mode="json"))


# -- the API ----------------------------------------------------------------------------------


@dataclass
class Caller:
    """An HTTP client bound to one identity's ``Authorization`` header."""

    client: httpx.AsyncClient
    headers: Mapping[str, str]
    name: str

    async def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self.client.get(path, headers=dict(self.headers), **kwargs)

    async def post(self, path: str, body: Any = None, **kwargs: Any) -> httpx.Response:
        if body is not None:
            kwargs["json"] = body
        return await self.client.post(path, headers=dict(self.headers), **kwargs)

    async def put(self, path: str, body: Any, *, if_match: str, **kwargs: Any) -> httpx.Response:
        headers = {**self.headers, "If-Match": if_match}
        return await self.client.put(path, headers=headers, json=body, **kwargs)


@dataclass
class ApiHandle:
    app: FastAPI
    client: httpx.AsyncClient


async def _startup_finished(limit_s: float = 120) -> None:
    """Wait for the API's startup hooks. ``compose_app`` waits only a short grace period and then
    serves while they run, so on a slow runner an intent could be validated before its write
    connector was registered and stay advisory (issue #706)."""
    pending = {t for t in asyncio.all_tasks() if t.get_name() == "ns-composition-startup"}
    if pending:
        _, late = await asyncio.wait(pending, timeout=limit_s)
        assert not late, f"the API startup hooks did not finish within {limit_s:.0f}s"


@contextlib.asynccontextmanager
async def running_api(
    validator: JwtValidator,
    producers_file: Path,
    *,
    stored_from: tuple[Any, str] | None = None,
) -> AsyncIterator[ApiHandle]:
    """A freshly composed API. Stored settings are read at composition (A1); with test overrides
    ``compose_app`` only takes a prebuilt snapshot, so ``stored_from=(cosmos, database)`` loads the
    SAME snapshot ``load_from_settings`` would (``load_stored_settings`` over the Cosmos admin
    repository) and hands it in as the ``stored_settings`` backend."""
    settings = Settings()
    backends: dict[str, object] = {}
    if stored_from is not None:
        cosmos, database = stored_from
        cloud = settings.cloud_profile.cloud.value  # the str the production loader passes too
        repository = CosmosAdminConfigRepository.from_client(
            cosmos,
            database=database,
            cloud=cloud,  # type: ignore[arg-type]
        )
        snapshot = await load_stored_settings(
            repository,
            CUSTOMER,
            cloud=cloud,  # type: ignore[arg-type]
        )
        assert snapshot.status == "loaded", snapshot.status
        backends["stored_settings"] = snapshot
    app = create_app(settings)
    configured = configure_ingest_from_settings(
        app,
        settings,
        IngestSettings(
            producers_file=producers_file, rate_limit_rps=100_000, rate_limit_burst=100_000
        ),
    )
    assert configured is True
    compose_app(app, settings, CompositionOverrides(authenticator=validator, backends=backends))
    async with app.router.lifespan_context(app):
        await _startup_finished()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://api.invalid"
        ) as client:
            yield ApiHandle(app, client)


# -- worker roles in process --------------------------------------------------------------------


@dataclass
class RoleRun:
    """The roles of one supervisor, running as a background task."""

    supervisor: RoleSupervisor
    task: asyncio.Task[None]
    names: tuple[str, ...]

    def states(self) -> dict[str, str]:
        return {r["name"]: f"{r['state']}:{r['reason']}" for r in self.supervisor.snapshot()}

    async def stop(self) -> None:
        self.supervisor.request_shutdown()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.task, timeout=120)


def start_roles(cfg: RuntimeConfig, names: tuple[str, ...]) -> RoleRun:
    supervisor = RoleSupervisor(role_factories(cfg, names))
    return RoleRun(supervisor, asyncio.create_task(supervisor.run()), names)


async def wait_for(
    probe: Callable[[], Any], what: str, *, limit_s: float = WAIT_SECONDS, interval: float = 0.0
) -> Any:
    """Bounded poll: the probe returns a truthy value when done. Fails with ``what`` on timeout."""
    started = time.monotonic()
    step = interval or POLL_SECONDS
    while True:
        value = await probe()
        if value:
            return value
        if time.monotonic() - started >= limit_s:
            raise AssertionError(f"timed out after {limit_s:.0f}s waiting for {what}")
        await asyncio.sleep(step)


# -- the sink ----------------------------------------------------------------------------------


@dataclass
class SinkHandle:
    server: SinkServer
    thread: threading.Thread
    directory: Path
    url: str = field(default="")
    host: str = field(default="127.0.0.1")

    def deliveries(self) -> list[dict[str, Any]]:
        return self.server.deliveries()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)


def start_sink(directory: Path) -> SinkHandle:
    """Item 1's stdlib sink on an ephemeral 127.0.0.1 port, serving from a thread."""
    server = make_server(directory, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, name="north-star-sink", daemon=True)
    thread.start()
    port = server.server_address[1]
    return SinkHandle(server, thread, directory, url=f"http://127.0.0.1:{port}/deliveries")
