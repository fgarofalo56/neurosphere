"""Fakes for the Purview connector tests: a recording transport over synthetic responses, an
in-memory target source and sink, and a RunContext builder. No network, no real ids."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from neurosphere_connector import CredentialBroker, RunContext, TokenRefusedError
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.catalog.labels import LabelRun

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
ACCOUNT = "acct-synthetic"
HOST = f"{ACCOUNT}.purview.azure.com"
#: Built from fragments so no credential-shaped literal sits in the source.
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "0" * 16
BLOB = "https://storesynthetic.blob.core.windows.net/finance/ledger"
SQL = "mssql://srv-synthetic.database.windows.net/db/dbo/customers"
OTHER = "https://storesynthetic.blob.core.windows.net/other/unmatched"
G_BLOB, G_SQL, G_OTHER, G_PROC = "g-blob", "g-sql", "g-other", "g-proc"


def search_page(*, token: str | None = None) -> dict[str, Any]:
    page: dict[str, Any] = {
        "@search.count": 3,
        "value": [
            {
                "id": G_BLOB,
                "qualifiedName": BLOB + "/",
                "name": "SYNTHETIC-DISPLAY-NAME",
                "classification": ["MICROSOFT.FINANCIAL.US.ABA_ROUTING_NUMBER"],
                "label": ["Example.Label"],
                "description": "SYNTHETIC-DESCRIPTION",
            },
            {
                "id": G_SQL,
                "qualifiedName": SQL,
                "classification": [],
                "label": [],
            },
            {"id": G_OTHER, "qualifiedName": OTHER, "classification": ["X"], "label": []},
        ],
    }
    if token:
        page["continuationToken"] = token
    return page


LINEAGE = {
    "baseEntityGuid": G_BLOB,
    "relations": [
        {"fromEntityId": G_BLOB, "toEntityId": G_PROC, "relationshipId": "r1"},
        {"fromEntityId": G_PROC, "toEntityId": G_SQL, "relationshipId": "r2"},
    ],
    "guidEntityMap": {},
}

Handler = Callable[[httpx.Request], httpx.Response]


def account(
    *, status: dict[str, int] | None = None, pages: int = 1, override: Handler | None = None
) -> Handler:
    """A synthetic account; ``status`` forces a code for a path fragment."""
    codes = status or {}
    served = {"n": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        if override is not None:
            return override(request)
        path = request.url.path
        for fragment, code in codes.items():
            if fragment in path:
                return httpx.Response(code, json={"errorMessage": "SYNTHETIC-BODY"})
        if path.endswith("/search/query"):
            served["n"] += 1
            more = served["n"] < pages
            return httpx.Response(200, json=search_page(token="next" if more else None))
        if "/atlas/v2/lineage/" in path:
            return httpx.Response(200, json=LINEAGE)
        return httpx.Response(404)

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
    def methods(self) -> set[str]:
        return {r.method for r in self.requests}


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
            "connector_id": "purview-a",
            "connector_kind": "purview",
            "domain_ids": [f"{cloud}:acme:neurosphere:domain:d1"],
            "settings": {"account_name": ACCOUNT, "read_lineage": True}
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
    targets: Sequence[str] = (BLOB, SQL),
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
