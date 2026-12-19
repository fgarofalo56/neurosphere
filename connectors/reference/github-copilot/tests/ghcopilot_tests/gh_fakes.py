"""Fakes for the github-copilot tests: a recording transport over SYNTHETIC payloads built from the
documented field names (the docs carry no example bodies), an in-memory usage sink and a RunContext
builder. No network, no real ids."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from neurosphere_connector import CredentialBroker, RunContext
from neurosphere_connector.vault import StaticCredentialResolver
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.estate.v1.usage_report import UsageReport

NOW = datetime(2026, 12, 19, 10, 30, tzinfo=UTC)
ORG = "synthetic-org"
SECRET_URI = "https://ns-test.vault.azure.net/secrets/github-reader"  # noqa: S105
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "0" * 16
LINK = "https://objects.githubusercontent.com/synthetic/report-1"
MARKERS = (
    "synthetic-login-a",
    "synthetic-login-b",
    "Synthetic Name A",
    "a@example.test",
    "b@example.test",
    "synthetic-team",
    "SYNTHETIC-EDITOR",
    "SYNTHETIC-LANGUAGE",
    "SYNTHETIC-MODEL",
    "SYNTHETIC-PROMPT-TEXT",
    "synthetic-user-login",
    FAKE_TOKEN,
)


def seat(
    n: int, *, plan: str = "business", last: str | None = None, pending: str | None = None
) -> dict[str, Any]:
    return {
        "created_at": "2026-01-01T00:00:00Z",
        "assignee": {
            "login": "synthetic-login-a" if n % 2 else "synthetic-login-b",
            "id": 1000 + n,
            "name": "Synthetic Name A",
            "email": "a@example.test" if n % 2 else "b@example.test",
        },
        "assigning_team": {"name": "synthetic-team"},
        "plan_type": plan,
        "pending_cancellation_date": pending,
        "last_activity_at": last,
        "last_activity_editor": "SYNTHETIC-EDITOR",
    }


SEATS = [
    seat(1, last="2026-12-18T09:00:00Z"),
    seat(2, plan="enterprise", last="2026-10-01T09:00:00Z", pending="2026-12-31"),
    seat(3, last=None),
]


def day_record(day: str, dau: int | None = 5) -> dict[str, Any]:
    return {
        "day": day,
        "enterprise_id": 7,
        "daily_active_users": dau,
        "weekly_active_users": 9,
        "monthly_active_users": 12,
        "user_initiated_interaction_count": 40,
        "code_generation_activity_count": 120,
        "code_acceptance_activity_count": 60,
        "loc_added_sum": 999,
        "totals_by_language_model": [
            {"language": "SYNTHETIC-LANGUAGE", "model": "SYNTHETIC-MODEL"}
        ],
        "user_login": "synthetic-user-login",
        "prompt": "SYNTHETIC-PROMPT-TEXT",
    }


def report_file(*days: str) -> dict[str, Any]:
    return {
        "report_start_day": "2026-11-22",
        "report_end_day": "2026-12-19",
        "day_totals": [day_record(d) for d in days],
    }


DAYS = ("2026-12-17", "2026-12-18", "2026-12-19")
Handler = Callable[[httpx.Request], httpx.Response]


def github_handler(
    *,
    seats: list[dict[str, Any]] | None = None,
    total: int | None = None,
    seats_status: int = 200,
    usage_status: int = 200,
    links: list[str] | None = None,
    file_body: bytes | None = None,
    file_status: int = 200,
    headers: dict[str, str] | None = None,
) -> Handler:
    rows = SEATS if seats is None else seats
    body = json.dumps(report_file(*DAYS)).encode() if file_body is None else file_body

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "api.github.com" and path.endswith("/copilot/billing/seats"):
            if seats_status != 200:
                return httpx.Response(
                    seats_status, json={"message": "SYNTHETIC-BODY"}, headers=headers
                )
            page = int(request.url.params.get("page", "1"))
            chunk = rows[(page - 1) * 100 : page * 100]
            return httpx.Response(
                200, json={"total_seats": len(rows) if total is None else total, "seats": chunk}
            )
        if path.endswith("/copilot/metrics/reports/organization-28-day/latest"):
            if usage_status != 200:
                return httpx.Response(usage_status, headers=headers)
            return httpx.Response(
                200,
                json={
                    "download_links": [LINK] if links is None else links,
                    "report_start_day": "2026-11-22",
                    "report_end_day": "2026-12-19",
                },
            )
        if str(request.url).startswith(LINK):
            return httpx.Response(file_status, content=body)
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
    def hosts(self) -> set[str | None]:
        return {r.url.host for r in self.requests}


@dataclass
class UsageSink:
    reports: list[UsageReport] = field(default_factory=list)

    async def emit(self, report: UsageReport) -> None:
        self.reports.append(report)

    def dump(self) -> str:
        return "".join(r.model_dump_json() for r in self.reports)


def config(
    *,
    cloud: str = "commercial",
    settings: dict[str, Any] | None = None,
    credential: dict[str, Any] | None = None,
) -> ConnectorConfig:
    cred = (
        {"kind": "key_vault_secret", "secret_uri": SECRET_URI} if credential is None else credential
    )
    return ConnectorConfig.model_validate(
        {
            "schema_version": "1.0.0",
            "connector_id": "gh-a",
            "connector_kind": "github_copilot",
            "domain_ids": [f"{cloud}:acme:neurosphere:domain:d1"],
            "settings": {"organization": ORG} if settings is None else settings,
            "credential": cred or None,
            "enabled": True,
        }
    )


class _Unused:
    async def emit(self, *_: Any, **__: Any) -> None:
        raise AssertionError("not used by this connector")

    async def create(self, **_: Any) -> bool:
        raise AssertionError("not used by this connector")


def pseudonym(vendor_user_id: str) -> str:
    digest = hashlib.sha256(vendor_user_id.encode("utf-8")).hexdigest()[:32]
    return f"commercial:acme:github_copilot:person:psn_{digest}"


def broker(*, present: bool = True) -> CredentialBroker:
    from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef

    ref = CredentialRef(name="primary", vault_ref=SECRET_URI)
    values = {SECRET_URI: FAKE_TOKEN} if present else {}
    return CredentialBroker(StaticCredentialResolver(values), [ref])


def context(
    recorder: Recorder,
    *,
    sink: UsageSink | None = None,
    cfg: ConnectorConfig | None = None,
    since: datetime | None = None,
    credentials: CredentialBroker | None = None,
) -> tuple[RunContext, UsageSink]:
    out = sink or UsageSink()
    ctx = RunContext(
        config=cfg or config(),
        credentials=credentials or broker(),
        http=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
        usage=out,
        inventory=_Unused(),  # type: ignore[arg-type]
        events=_Unused(),  # type: ignore[arg-type]
        pseudonymize=pseudonym,
        clock=lambda: NOW,
        since=since,
    )
    return ctx, out
