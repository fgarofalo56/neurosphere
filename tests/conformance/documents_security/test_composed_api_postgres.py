"""The REAL API composition on PostgreSQL (PRP-89 criterion 9): ``NS_PLATFORM=kubernetes``.

Every store comes from the installed adapter package through ``select_backends``. The requests
use the authenticated harness of ``services/api/tests`` (``authz``, ``runtime_api``): its
dev-issuer token validator and its clock are the only overrides, and no store is replaced.

Fixtures: ``tests/conformance/conftest.py`` (the server), plus one migrated schema of its own for
this module, because the harness has one fixed customer id.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from neurosphere_adapters_postgres.foundation.policy import PostgresPolicyAdminRepository
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.schema import apply_migrations
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_api.app import create_app
from neurosphere_api.runtime import ComponentRegistry, CompositionOverrides, compose_app
from neurosphere_core.auth.scope import (
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    customer_control_domain_id,
    principal_document_id,
)
from neurosphere_core.cloud import Settings

# The API's test harness is no installed package, so only its directory goes on ``sys.path``.
_API_TESTS = Path(__file__).resolve().parents[3] / "services" / "api" / "tests"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from authz.authz_helpers import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    OPERATIONS,
    FakeClock,
    make_validator,
)
from runtime_api.runtime_helpers import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    Composed,
    composed_principal_id,
    configure_auth_env,
)

pytestmark = pytest.mark.portable

STEWARD = "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5"
OUTSIDER = "7d2e3f4a-5b6c-4d7e-8f90-a1b2c3d4e5f6"
ADMIN = "8e3f4a5b-6c7d-4e8f-90a1-b2c3d4e5f6a7"
AUDITOR = "9f4a5b6c-7d8e-4f90-a1b2-c3d4e5f6a7b8"
TARGET = "a05b6c7d-8e9f-4a01-b2c3-d4e5f6a7b8c9"
CONTROL = customer_control_domain_id("commercial", CUSTOMER)
ENTITIES = "/api/v1/catalog/entities"
IDENTITY = "/api/v1/admin/identity/principals"
AUDIT = "/api/v1/audit"

#: The components that must be up on the stores of PRP-89.
FOUNDATION = (
    "authz",
    "policy_store",
    "revocation",
    "catalog",
    "audit",
    "policy_admin",
    "revocation_service",
)
#: The components PRP-90's data-plane stores (and PRP-92's object store) bring up.
DATA_PLANE = ("aggregates", "ledger", "federation", "map", "realtime", "replay")
#: Every component that still blocks readiness, with its reason. The first group asks for a port
#: that PRP-91 (control plane) registers; the second group only misses a component of the first.
MISSING_STORE = (
    "evaluation",
    "recommendations",
    "review_router",
    "reports",
    "mcp_admin",
    "gateway_plane",
)
MISSING_DEPENDENCY = {
    "hitl": "hitl_service_unavailable",
    "action_plane": "hitl_service_unavailable",
}


def _drop(settings: PostgresSettings) -> None:
    async def run() -> None:
        db = PgDatabase(settings)
        try:
            async with db.connection() as connection:
                await connection.execute(f'DROP SCHEMA IF EXISTS "{settings.db_schema}" CASCADE')
        finally:
            await db.close()

    asyncio.run(run())


def _policy(object_id: str, *roles: tuple[Role, tuple[str, ...]]) -> PrincipalPolicy:
    principal = composed_principal_id(object_id)
    expires = datetime.now(UTC) + timedelta(days=7)
    return PrincipalPolicy(
        id=principal_document_id(principal),
        customer_id=CUSTOMER,
        principal_id=principal,
        domain_memberships=tuple(dict.fromkeys(d for _, domains in roles for d in domains)),
        role_assignments=tuple(
            PolicyRoleAssignment(
                assignment_id=f"ra-{role.value}",
                role=role,
                domain_ids=domains,
                expires_at=expires,
            )
            for role, domains in roles
        ),
    )


@pytest.fixture(scope="module")
def migrated(pg_settings: PostgresSettings) -> Iterator[PostgresSettings]:
    """A migrated schema of this module, with the five principals' policies stored."""
    settings = pg_settings.model_copy(update={"db_schema": f"ns_test_{uuid.uuid4().hex[:12]}"})

    async def prepare() -> None:
        db = PgDatabase(settings)
        try:
            await apply_migrations(db)
            policies = PostgresPolicyAdminRepository(db)
            for policy in (
                _policy(STEWARD, (Role.DOMAIN_STEWARD, (FINANCE,))),
                _policy(OUTSIDER, (Role.VIEWER, (OPERATIONS,))),
                _policy(ADMIN, (Role.ADMIN, (FINANCE, OPERATIONS, CONTROL))),
                _policy(AUDITOR, (Role.SECURITY_AUDITOR, (FINANCE,))),
                _policy(TARGET, (Role.ANALYST, (OPERATIONS,))),
            ):
                await policies.put_principal_policy(policy, if_match=None)
        finally:
            await db.close()

    try:
        asyncio.run(prepare())
        yield settings
    finally:
        _drop(settings)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith("NS_") and not name.startswith("NS_PORTABLE_"):
            monkeypatch.delenv(name)


def _select_postgres(monkeypatch: pytest.MonkeyPatch, settings: PostgresSettings) -> None:
    """What an operator sets: the platform, the environment and ``NS_POSTGRES_*``."""
    password = settings.password
    assert password is not None
    values = {
        "NS_ENV": "local",
        "NS_PLATFORM": "kubernetes",
        "NS_POSTGRES_HOST": settings.host,
        "NS_POSTGRES_PORT": str(settings.port),
        "NS_POSTGRES_DATABASE": settings.database,
        "NS_POSTGRES_USER": settings.user,
        "NS_POSTGRES_AUTH": "password",
        "NS_POSTGRES_PASSWORD": password.get_secret_value(),
        "NS_POSTGRES_SCHEMA": settings.db_schema,
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    configure_auth_env(monkeypatch)


def _forbid_azure(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace every module-level reference to an Azure client or credential constructor (as
    ``services/api/tests/runtime_backends/test_non_azure_composition.py`` does)."""
    from azure.cosmos import CosmosClient as SyncCosmosClient
    from azure.cosmos.aio import CosmosClient
    from azure.identity import DefaultAzureCredential as SyncCredential
    from azure.identity.aio import DefaultAzureCredential
    from neurosphere_core.clients import create_cosmos_client

    called: list[str] = []
    originals = {
        id(value): label
        for label, value in {
            "create_cosmos_client": create_cosmos_client,
            "CosmosClient": CosmosClient,
            "CosmosClient(sync)": SyncCosmosClient,
            "DefaultAzureCredential": DefaultAzureCredential,
            "DefaultAzureCredential(sync)": SyncCredential,
        }.items()
    }

    def tripwire(label: str) -> Any:
        def fail(*_args: Any, **_kwargs: Any) -> Any:
            called.append(label)
            raise AssertionError(f"{label} must not be called off Azure")

        return fail

    for module in list(sys.modules.values()):
        for name, value in list(getattr(module, "__dict__", {}).items()):
            if id(value) in originals:
                monkeypatch.setattr(module, name, tripwire(originals[id(value)]))
    return called


def _compose(overrides: CompositionOverrides | None = None) -> Any:
    settings = Settings()
    app = create_app(settings)
    return app, compose_app(app, settings, overrides)


def _settled_readiness(client: TestClient) -> tuple[int, dict[str, str]]:
    """``/readyz`` once the ``postgres`` step has ended (a refused connect takes seconds)."""
    deadline = time.monotonic() + 45
    while True:
        response = client.get("/readyz")
        details: dict[str, str] = response.json()["dependencies"]
        if "composition.postgres.pending" not in details or time.monotonic() > deadline:
            return response.status_code, details
        time.sleep(0.1)


def _step_reason(registry: ComponentRegistry, details: dict[str, str]) -> str | None:
    status = registry.get("postgres")
    assert status.state == "failed"
    assert status.blocks_readiness
    assert details[f"composition.postgres.{status.reason}"] == "unavailable"
    return status.reason


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, migrated: PostgresSettings) -> Iterator[Any]:
    """``(composed app, running client)`` with the harness's token validator."""
    _select_postgres(monkeypatch, migrated)
    clock = FakeClock(time.time())
    app, registry = _compose(CompositionOverrides(authenticator=make_validator(clock), clock=clock))
    composed = Composed(app=app, registry=registry, clock=clock)
    with composed.client() as client:
        yield composed, client


# -- composition and readiness ---------------------------------------------------------------------


def test_the_foundation_is_up_and_only_later_stores_block_readiness(
    monkeypatch: pytest.MonkeyPatch, migrated: PostgresSettings
) -> None:
    """The production path: no override of any kind."""
    _select_postgres(monkeypatch, migrated)
    azure_calls = _forbid_azure(monkeypatch)
    app, registry = _compose()
    assert {name: registry.get(name).state for name in FOUNDATION} == dict.fromkeys(
        FOUNDATION, "ok"
    )
    with TestClient(app) as client:
        status, details = _settled_readiness(client)
    assert registry.get("postgres").state == "ok"
    assert status == 503
    assert {name: registry.get(name).state for name in DATA_PLANE} == dict.fromkeys(
        DATA_PLANE, "ok"
    )
    expected = {**dict.fromkeys(MISSING_STORE, "platform_backend_missing"), **MISSING_DEPENDENCY}
    assert {s.name: s.code for s in registry.blocking()} == expected
    assert {name for name, value in details.items() if value != "ok"} == {
        "composition",
        *(f"composition.{name}.{reason}" for name, reason in expected.items()),
    }
    assert azure_calls == []


def test_an_unmigrated_schema_is_schema_drift(
    monkeypatch: pytest.MonkeyPatch, pg_settings: PostgresSettings
) -> None:
    settings = pg_settings.model_copy(update={"db_schema": f"ns_test_{uuid.uuid4().hex[:12]}"})
    _select_postgres(monkeypatch, settings)
    app, registry = _compose()
    with TestClient(app) as client:
        _status, details = _settled_readiness(client)
    assert _step_reason(registry, details) == "postgres_schema_drift"

    async def schema_exists() -> bool:
        db = PgDatabase(pg_settings)
        try:
            async with db.connection() as connection:
                return await connection.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = $1)",
                    settings.db_schema,
                )
        finally:
            await db.close()

    created = asyncio.run(schema_exists())
    assert created is False  # startup applied nothing, although ``NS_ENV`` is local


def test_an_unreachable_database_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    migrated: PostgresSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        closed_port = listener.getsockname()[1]
    settings = migrated.model_copy(update={"port": closed_port, "user": "marker_user"})
    _select_postgres(monkeypatch, settings)
    app, registry = _compose()
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        _status, details = _settled_readiness(client)
    assert _step_reason(registry, details) == "postgres_unavailable"
    shown = f"{details} {caplog.text}"
    assert str(closed_port) not in shown
    assert "marker_user" not in shown


# -- requests --------------------------------------------------------------------------------------


def _agent(name: str) -> dict[str, Any]:
    example = (
        Path(__file__).resolve().parents[3]
        / "packages/contracts/schemas/catalog/v1/examples/valid/agent.minimal-and-typical.json"
    )
    body: dict[str, Any] = json.loads(example.read_text(encoding="utf-8"))
    body.update(
        id=f"commercial:{CUSTOMER}:foundry:agent:{name}",
        domain_id=FINANCE,
        current_version_id=None,
        external_agent_id=None,
        display_name=f"Agent {name}",
        attributes=None,
    )
    return body


def test_a_catalog_read_needs_a_token_and_the_domain(world: Any) -> None:
    composed, client = world
    body = _agent("composed-read")
    created = client.post(ENTITIES, json=body, headers=composed.auth(STEWARD))
    assert created.status_code == 201, created.text
    path = f"{ENTITIES}/{body['id']}"

    read = client.get(path, headers=composed.auth(STEWARD))
    assert read.status_code == 200, read.text
    assert read.json()["display_name"] == "Agent composed-read"
    assert read.headers["ETag"] == created.headers["ETag"]
    listed = client.get(ENTITIES, headers=composed.auth(STEWARD)).json()["items"]
    assert body["id"] in {item["id"] for item in listed}

    assert client.get(path).status_code == 401
    assert client.get(ENTITIES).status_code == 401
    refused = client.get(path, headers=composed.auth(OUTSIDER))
    assert refused.status_code == 403, refused.text
    assert "Agent composed-read" not in refused.text
    other = client.get(ENTITIES, headers=composed.auth(OUTSIDER))
    assert other.status_code == 200
    assert other.json()["items"] == []


def test_a_policy_write_is_conditional_audited_and_searchable(world: Any) -> None:
    composed, client = world
    principal = composed_principal_id(TARGET)
    path = f"{IDENTITY}/{principal}"
    before = client.get(path, headers=composed.auth(ADMIN))
    assert before.status_code == 200, before.text
    etag = before.headers["ETag"]

    def assign(assignment: str, if_match: str, actor: str = ADMIN) -> Any:
        return client.put(
            f"{path}/role-assignments/{assignment}",
            json={
                "schema_version": "1.0.0",
                "op": "assign",
                "principal_id": principal,
                "assignment_id": assignment,
                "role": "viewer",
                "domain_ids": [FINANCE],
                "reason": "access_request",
            },
            headers={**composed.auth(actor), "If-Match": if_match},
        )

    written = assign("ra-composed", etag)
    assert written.status_code == 200, written.text
    second_etag = written.headers["ETag"]
    assert second_etag != etag
    stale = assign("ra-late", etag)
    assert (stale.status_code, stale.json()["reason"]) == (409, "policy_modified")
    again = assign("ra-composed-2", second_etag)  # the header the write returned works as is
    assert again.status_code == 200, again.text
    assert assign("ra-denied", again.headers["ETag"], actor=STEWARD).status_code == 403

    after = client.get(path, headers=composed.auth(ADMIN)).json()
    assignments = {a["assignment_id"] for a in after["assignments"]}
    assert {"ra-composed", "ra-composed-2"} <= assignments
    assert not assignments & {"ra-late", "ra-denied"}

    verified = client.get(
        f"{AUDIT}/chains/{CUSTOMER}.finance/verify", headers=composed.auth(AUDITOR)
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["ok"] is True, verified.text
    assert verified.json()["records_checked"] >= 4  # before and after of two writes

    now = datetime.now(UTC)
    window = {
        "since": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "until": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operation": "policy.role_assign",
    }
    found = client.get(f"{AUDIT}/search", params=window, headers=composed.auth(AUDITOR))
    assert found.status_code == 200, found.text
    records = [item["record"] for item in found.json()["items"]]
    outcomes = [r["outcome"]["result"] for r in records if r["kind"] == "after"]
    assert outcomes.count("succeeded") == 2
    assert client.get(f"{AUDIT}/search", params=window).status_code == 401
    assert (
        client.get(f"{AUDIT}/search", params=window, headers=composed.auth(STEWARD)).status_code
        == 403
    )
