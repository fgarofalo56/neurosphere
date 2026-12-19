"""Fakes for the Unity Catalog connector tests: a synthetic workspace answering the fixed
statements, an in-memory target source and sink, a RunContext builder and an in-memory external
lineage store for the push connector. No network, no real ids."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from neurosphere_connector import CredentialBroker, RunContext, TokenRefusedError
from neurosphere_connector.vault import SecretValue
from neurosphere_connector_unity_catalog import queries
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.catalog.labels import LabelRun
from neurosphere_core.catalog.lineage_export import ObjectRef

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)
HOST = "adb-1000000000000001.1.azuredatabricks.net"
WAREHOUSE = "abcdef0123456789"
#: Built from fragments so no credential-shaped literal sits in the source.
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "0" * 16
ORDERS = "main.sales.orders"
CUSTOMERS = "main.sales.customers"
UNMATCHED = "main.sales.other"

TABLE_TAG_ROWS: list[list[Any]] = [
    ["main", "sales", "orders", "class.email_address", ""],
    ["main", "sales", "orders", "data_owner", "SYNTHETIC-OWNER"],  # ungoverned: ignored
    ["main", "sales", "orders", "sensitivity", "confidential"],  # governed
    ["main", "sales", "other", "sensitivity", "public"],
]
COLUMN_TAG_ROWS: list[list[Any]] = [
    ["Main", "Sales", "Customers", "email", "class.email_address", ""],
    ["main", "sales", "customers", "ssn", "class.us_ssn", None],
]
GOVERNED_ROWS: list[list[Any]] = [["sensitivity"], ["class.email_address"]]
LINEAGE_ROWS: list[list[Any]] = [
    ["main.sales.orders", "main.sales.customers"],
    ["main.sales.orders", "main.sales.other"],
]

Handler = Callable[[httpx.Request], httpx.Response]


def ok(rows: list[list[Any]], **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "statement_id": "stmt-synthetic",
        "status": {"state": "SUCCEEDED"},
        "manifest": {"truncated": False},
        "result": {"data_array": rows},
    }
    body.update(extra)
    return body


def workspace(
    *,
    status: dict[str, int] | None = None,
    bodies: dict[str, dict[str, Any]] | None = None,
) -> Handler:
    """A synthetic workspace. ``status``/``bodies`` override by statement constant name."""
    codes = status or {}
    overrides = bodies or {}
    defaults = {
        "GOVERNED_TAGS": ok(GOVERNED_ROWS),
        "TABLE_TAGS": ok(TABLE_TAG_ROWS),
        "COLUMN_TAGS": ok(COLUMN_TAG_ROWS),
        "TABLE_LINEAGE": ok(LINEAGE_ROWS),
    }

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data_array": [], "next_chunk_internal_link": None})
        payload = json.loads(request.content)
        name = next(n for n in defaults if getattr(queries, n) == payload["statement"])
        if name in codes:
            return httpx.Response(codes[name], json={"message": "SYNTHETIC-BODY"})
        return httpx.Response(200, json=overrides.get(name, defaults[name]))

    return handle


@dataclass
class Targets:
    items: Sequence[str]

    async def targets(self) -> Sequence[str]:
        return list(self.items)


@dataclass
class Sink:
    runs: list[LabelRun] = field(default_factory=list)

    async def record(self, run: LabelRun) -> None:
        self.runs.append(run)


class Tokens:
    def __init__(self, refuse: bool = False) -> None:
        self.refuse = refuse
        self.asked: list[str] = []

    async def get(self, scope: str) -> SecretValue:
        self.asked.append(scope)
        if self.refuse:
            raise TokenRefusedError("connector_credential_unavailable")
        return SecretValue(FAKE_TOKEN)


@dataclass
class Recorder:
    handler: Handler
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    @property
    def hosts(self) -> set[str]:
        return {r.url.host for r in self.requests}

    @property
    def statements(self) -> list[str]:
        return [json.loads(r.content)["statement"] for r in self.requests if r.method == "POST"]


def config(
    *,
    cloud: str = "commercial",
    settings: dict[str, Any] | None = None,
    credential: dict[str, Any] | None = None,
) -> ConnectorConfig:
    cred = {"kind": "managed_identity"} if credential is None else credential
    return ConnectorConfig.model_validate(
        {
            "schema_version": "1.0.0",
            "connector_id": "unity-a",
            "connector_kind": "unity_catalog",
            "domain_ids": [f"{cloud}:acme:neurosphere:domain:d1"],
            "settings": {
                "workspace_host": HOST,
                "warehouse_id": WAREHOUSE,
                "catalogs": "main",
                "read_lineage": True,
            }
            if settings is None
            else settings,
            "credential": cred or None,
            "enabled": True,
        }
    )


class _Unused:
    async def emit(self, *_: Any, **__: Any) -> None:
        raise AssertionError("not used by this connector")

    async def create(self, **_: Any) -> bool:
        raise AssertionError("not used by this connector")


class _NoResolver:
    async def resolve(self, ref: Any) -> SecretValue:
        raise AssertionError("no key vault credential is used")


def context(
    recorder: Recorder,
    *,
    targets: Sequence[str] = (ORDERS, CUSTOMERS),
    sink: Sink | None = None,
    tokens: Tokens | None = None,
    cfg: ConnectorConfig | None = None,
    extras: dict[str, object] | None = None,
) -> tuple[RunContext, Sink]:
    out = sink or Sink()
    ctx = RunContext(
        config=cfg or config(),
        credentials=CredentialBroker(_NoResolver()),
        http=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
        usage=_Unused(),  # type: ignore[arg-type]
        inventory=_Unused(),  # type: ignore[arg-type]
        events=_Unused(),  # type: ignore[arg-type]
        pseudonymize=lambda vendor_user_id: vendor_user_id,
        clock=lambda: NOW,
        extras=(
            extras
            if extras is not None
            else {"label_targets": Targets(list(targets)), "label_sink": out}
        ),
        tokens=tokens or Tokens(),
    )
    return ctx, out


# -- external lineage store (push connector) ----------------------------------------------------


@dataclass
class FakeLineage:
    """In-memory external metadata objects and relationships; ``foreign`` ones are not ours."""

    objects: set[str] = field(default_factory=set)
    relationships: set[tuple[ObjectRef, ObjectRef]] = field(default_factory=set)
    fail_on_create: int | None = None
    fail_deletes: bool = False
    drop_after_create: bool = False
    calls: list[str] = field(default_factory=list)
    _creates: int = 0

    def _count_create(self) -> None:
        self._creates += 1
        if self.fail_on_create is not None and self._creates >= self.fail_on_create:
            raise RuntimeError("SYNTHETIC create failure")

    async def create_external_metadata(
        self, name: str, *, system_type: str, entity_type: str, description: str
    ) -> None:
        self.calls.append(f"create_object:{name}")
        self._count_create()
        if not self.drop_after_create:
            self.objects.add(name)

    async def external_metadata_exists(self, name: str) -> bool:
        self.calls.append(f"get_object:{name}")
        return name in self.objects

    async def delete_external_metadata(self, name: str) -> None:
        self.calls.append(f"delete_object:{name}")
        if self.fail_deletes:
            raise RuntimeError("SYNTHETIC delete failure")
        self.objects.discard(name)

    async def create_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"create_rel:{source.name}->{target.name}")
        self._count_create()
        if not self.drop_after_create:
            self.relationships.add((source, target))

    async def list_relationships(
        self, obj: ObjectRef, direction: str
    ) -> Sequence[tuple[ObjectRef, ObjectRef]]:
        self.calls.append(f"list:{obj.name}:{direction}")
        if direction == "UPSTREAM":
            return [(s, t) for s, t in self.relationships if t == obj]
        return [(s, t) for s, t in self.relationships if s == obj]

    async def delete_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"delete_rel:{source.name}->{target.name}")
        if self.fail_deletes:
            raise RuntimeError("SYNTHETIC delete failure")
        self.relationships.discard((source, target))
