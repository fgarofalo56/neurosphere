"""Fakes for the m365-copilot tests: a recording transport over synthetic fixtures, an in-memory
usage sink and a RunContext builder. No network, no real ids."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from neurosphere_connector import CredentialBroker, RunContext, TokenRefusedError
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.estate.v1.usage_report import UsageReport

FIXTURES = Path(__file__).parent / "fixtures"
USAGE_CSV = (FIXTURES / "usage_d28.csv").read_bytes()
AUDIT_BLOB = json.loads((FIXTURES / "audit_blob.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 19, 10, 30, tzinfo=UTC)
SINCE = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
#: Built from fragments so no GUID-shaped literal sits in the source.
TENANT = "-".join(["1" * 8, "2" * 4, "3" * 4, "4" * 4, "5" * 12])
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "0" * 16
MARKERS = (
    "SYNTHETIC-DOC-NAME",
    "secret-site",
    "SYNTHETIC-ITEM-ID",
    "context-doc",
    "SYNTHETIC-PROMPT-TEXT",
    "SYNTHETIC-THREAD",
    "SYNTHETIC-AGENT-NAME",
    "syntheticagent",
    "SYNTHETIC-POLICY-TEXT",
    "SYNTHETICHASH",
    "SYNTHETICNAME",
    "example.test",
    FAKE_TOKEN,
)
ROOT = f"https://manage.office.com/api/v1.0/{TENANT}/activity/feed"


def blob_uri(n: int = 1) -> str:
    return f"{ROOT}/audit/synthetic-blob-{n}"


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
class UsageSink:
    reports: list[UsageReport] = field(default_factory=list)

    async def emit(self, report: UsageReport) -> None:
        self.reports.append(report)

    def dump(self) -> str:
        return "".join(r.model_dump_json() for r in self.reports)


Handler = Callable[[httpx.Request], httpx.Response]


def tenant_handler(
    *,
    usage: bytes | None = USAGE_CSV,
    usage_status: int = 200,
    blobs: dict[str, list[list[object]]] | None = None,
    list_status: int = 200,
    list_error_code: str | None = None,
    extra_uri: str | None = None,
    extra_blobs: int = 0,
) -> Handler:
    """``blobs`` maps a window ``startTime`` to the record lists of its content blobs."""
    by_window = {"2026-12-19T08:00:00": [AUDIT_BLOB]} if blobs is None else blobs
    store: dict[str, list[object]] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "graph.microsoft.com":
            if usage_status != 200:
                return httpx.Response(usage_status, json={"error": {"message": "SYNTHETIC-BODY"}})
            return httpx.Response(200, content=usage or b"")
        if path.endswith("/subscriptions/content"):
            if list_status != 200:
                body = {"error": {"code": list_error_code or "AF50000", "message": "SYNTHETIC"}}
                return httpx.Response(list_status, json=body)
            start = request.url.params.get("startTime", "")
            listing = []
            for records in by_window.get(start, []):
                uri = blob_uri(len(store) + 1)
                store[uri] = records
                listing.append({"contentType": "Audit.General", "contentUri": uri})
            for i in range(extra_blobs):
                uri = blob_uri(900 + i)
                store[uri] = []
                listing.append({"contentType": "Audit.General", "contentUri": uri})
            if extra_uri:
                listing.append({"contentType": "Audit.General", "contentUri": extra_uri})
            return httpx.Response(200, json=listing)
        uri = str(request.url)
        if uri in store:
            return httpx.Response(200, json=store[uri])
        return httpx.Response(404)

    return handle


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
            "connector_id": "m365-a",
            "connector_kind": "m365_copilot",
            "domain_ids": [f"{cloud}:acme:neurosphere:domain:d1"],
            "settings": {"tenant_id": TENANT} if settings is None else settings,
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


def pseudonym(vendor_user_id: str) -> str:
    digest = hashlib.sha256(vendor_user_id.encode("utf-8")).hexdigest()[:32]
    return f"commercial:acme:m365_copilot:person:psn_{digest}"


def context(
    recorder: Recorder,
    *,
    sink: UsageSink | None = None,
    tokens: Tokens | None = None,
    cfg: ConnectorConfig | None = None,
    since: datetime | None = SINCE,
) -> tuple[RunContext, UsageSink]:
    out = sink or UsageSink()
    ctx = RunContext(
        config=cfg or config(),
        credentials=CredentialBroker(_NoResolver()),
        http=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
        usage=out,
        inventory=_Unused(),  # type: ignore[arg-type]
        events=_Unused(),  # type: ignore[arg-type]
        pseudonymize=pseudonym,
        clock=lambda: NOW,
        since=since,
        tokens=tokens or Tokens(),
    )
    return ctx, out
