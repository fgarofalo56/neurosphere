"""Fakes for the anthropic-claude tests: a recording transport over SYNTHETIC payloads shaped like
the documentation's example responses (ids, names, emails and amounts replaced), in-memory sinks
and a RunContext builder. No network, no real ids, no real key. Key-shaped strings are assembled
at run time so no literal in this file matches a key pattern."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from neurosphere_connector import CredentialBroker, RunContext
from neurosphere_connector.vault import StaticCredentialResolver
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef
from neurosphere_contracts.estate.v1.usage_report import UsageReport

NOW = datetime(2026, 12, 19, 10, 30, tzinfo=UTC)
SECRET_URI = "https://ns-test.vault.azure.net/secrets/anthropic-admin"  # noqa: S105
FAKE_KEY = "key" + "-SYNTHETIC-" + "0" * 16
#: A full key string, as a hint or a leak would carry it; built at run time, random per run.
FULL_KEY = "sk" + "-ant-" + "api03-" + uuid.uuid4().hex + uuid.uuid4().hex
KEY_HINT = "sk" + "-ant-" + "api03-R2D...igAA"
EMAIL = "synthetic.dev@example.test"
CONTENT = "SYNTHETIC-PROMPT-TEXT please summarise the quarterly plan"
MARKERS = (
    EMAIL,
    "synthetic-key-name",
    "SYNTHETIC-TERMINAL",
    "192.0.2.34",
    "SYNTHETIC-AGENT",
    "user_SYNTHETICUSER01",
    "SYNTHETIC-FILENAME",
    CONTENT,
    KEY_HINT,
    FULL_KEY,
    FAKE_KEY,
)


def usage_row(
    day: str, model: str | None, total: int | None = 1000, requests: int = 10
) -> dict[str, Any]:
    return {
        "starting_at": f"{day}T00:00:00Z",
        "ending_at": _next(day),
        "group": {"model": model, "actor": None, "workspace_id": None, "api_key_id": None},
        "usage": {
            "uncached_input_tokens": 400,
            "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 50},
            "cache_read_input_tokens": 100,
            "output_tokens": 450,
            "total_tokens": total,
            "server_tool_use": {"web_search_requests": 1},
            "requests": requests,
        },
    }


def cost_row(day: str, model: str | None, amount: str = "12345.000000") -> dict[str, Any]:
    return {
        "starting_at": f"{day}T00:00:00Z",
        "ending_at": _next(day),
        "group": {"model": model, "actor": None},
        "cost": {"amount": amount, "currency": "USD", "list_amount": "99999.0", "requests": 3},
    }


def _next(day: str) -> str:
    from datetime import date, timedelta

    return f"{(date.fromisoformat(day) + timedelta(days=1)).isoformat()}T00:00:00Z"


def code_record(day: str, email: str = EMAIL, sessions: int | None = 5) -> dict[str, Any]:
    return {
        "date": f"{day}T00:00:00Z",
        "actor": {"type": "user_actor", "email_address": email},
        "organization_id": "synthetic-org-id",
        "customer_type": "api",
        "terminal_type": "SYNTHETIC-TERMINAL",
        "subscription_type": None,
        "is_remote": False,
        "core_metrics": {
            "num_sessions": sessions,
            "lines_of_code": {"added": 100, "removed": 40},
            "commits_by_claude_code": 2,
            "pull_requests_by_claude_code": 1,
        },
        "tool_actions": {
            "edit_tool": {"accepted": 45, "rejected": 5},
            "multi_edit_tool": {"accepted": 12, "rejected": 2},
            "write_tool": {"accepted": 8, "rejected": 1},
            "notebook_edit_tool": {"accepted": 3, "rejected": 0},
        },
        "model_breakdown": [
            {
                "model": "claude-opus-5-5",
                "tokens": {"input": 1000, "output": 350, "cache_read": 100, "cache_creation": 50},
                "estimated_cost": {"currency": "USD", "amount": 113},
            }
        ],
        "prompt": CONTENT,
        "file_path": "/home/synthetic/SYNTHETIC-FILENAME.py",
    }


def api_actor_record(day: str) -> dict[str, Any]:
    record = code_record(day)
    record["actor"] = {"type": "api_actor", "api_key_name": "synthetic-key-name"}
    return record


def workspace(n: int) -> dict[str, Any]:
    return {
        "id": f"wrkspc_01SyntheticWs{n:02d}",
        "type": "workspace",
        "name": f"Synthetic Workspace {n}",
        "archived_at": None,
        "compartment_id": "synthetic-compartment",
        "created_at": "2026-10-30T23:58:27.427722Z",
        "data_residency": {
            "allowed_inference_geos": "unrestricted",
            "default_inference_geo": "global",
            "workspace_geo": "us",
        },
        "display_color": "#6C5BB9",
        "external_key_id": None,
        "tags": {"owner": EMAIL},
        "user_profile_id": None,
    }


def api_key(n: int, *, name: str = "Synthetic Developer Key") -> dict[str, Any]:
    return {
        "id": f"apikey_01SyntheticKey{n:02d}",
        "type": "api_key",
        "created_at": "2026-10-30T23:58:27.427722Z",
        "created_by": {"id": "user_SYNTHETICUSER01", "type": "user"},
        "expires_at": None,
        "key_type": "user",
        "name": name,
        "partial_key_hint": KEY_HINT,
        "principal": {"type": "user_actor", "user_id": "user_SYNTHETICUSER01"},
        "scope": {"type": "workspace", "workspace_id": "wrkspc_01SyntheticWs01"},
        "status": "active",
        # Not a documented field: a key value that must never be read even if a payload had one.
        "key": FULL_KEY,
    }


def activity(n: int, day: str, kind: str = "claude_chat_created") -> dict[str, Any]:
    return {
        "id": f"activity_01Synthetic{n:04d}",
        "created_at": f"{day}T08:09:10Z",
        "organization_id": "org_01Synthetic",
        "organization_uuid": "synthetic-org-uuid",
        "actor": {
            "type": "user_actor",
            "email_address": EMAIL,
            "user_id": "user_SYNTHETICUSER01",
            "ip_address": "192.0.2.34",
            "user_agent": "SYNTHETIC-AGENT",
        },
        "type": kind,
        "claude_chat_id": "claude_chat_01Synthetic",
        "filename": "SYNTHETIC-FILENAME.pdf",
        "message": CONTENT,
    }


DAYS = (
    "2026-12-12",
    "2026-12-13",
    "2026-12-14",
    "2026-12-15",
    "2026-12-16",
    "2026-12-17",
    "2026-12-18",
)
Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class Vendor:
    """A fake api.anthropic.com. Every field can be overridden per test."""

    usage: list[dict[str, Any]] = field(
        default_factory=lambda: [usage_row(d, m) for d in DAYS for m in ("claude-opus-5-5", None)]
    )
    cost: list[dict[str, Any]] = field(
        default_factory=lambda: [cost_row(d, "claude-opus-5-5") for d in DAYS]
    )
    refreshed: str | None = "2026-12-19T04:02:11Z"
    workspaces: list[dict[str, Any]] = field(default_factory=lambda: [workspace(1), workspace(2)])
    keys: list[dict[str, Any]] = field(default_factory=lambda: [api_key(1), api_key(2)])
    code: Mapping[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {d: [code_record(d), api_actor_record(d)] for d in DAYS}
    )
    activities: Mapping[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {
            d: [activity(i, d) for i in range(3)] + [activity(9, d, "claude_file_uploaded")]
            for d in DAYS
        }
    )
    status: Mapping[str, int] = field(default_factory=dict)
    page_size: int = 1000
    headers: dict[str, str] = field(default_factory=dict)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in self.status:
            body = {"type": "error", "error": {"message": "SYNTHETIC-BODY " + EMAIL}}
            return httpx.Response(self.status[path], json=body, headers=self.headers)
        params = request.url.params
        if path == "/v1/organizations/analytics/usage":
            return self._analytics(self.usage, params)
        if path == "/v1/organizations/analytics/cost":
            return self._analytics(self.cost, params)
        if path == "/v1/organizations/workspaces":
            return self._list(self.workspaces, params)
        if path == "/v1/organizations/api_keys":
            return self._list(self.keys, params)
        if path == "/v1/organizations/usage_report/claude_code":
            rows = list(self.code.get(params["starting_at"], []))
            start = int(params.get("page", "0"))
            chunk = rows[start : start + self.page_size]
            more = start + self.page_size < len(rows)
            return httpx.Response(
                200,
                json={
                    "data": chunk,
                    "has_more": more,
                    "next_page": str(start + self.page_size) if more else None,
                },
            )
        if path == "/v1/compliance/activities":
            day = params["created_at.gte"][:10]
            return self._list(list(self.activities.get(day, [])), params)
        return httpx.Response(404)

    def _analytics(self, rows: list[dict[str, Any]], params: Any) -> httpx.Response:
        start = int(params.get("page", "0"))
        lo, hi = params["starting_at"], params["ending_at"]
        inside = [r for r in rows if lo <= r["starting_at"] < hi]
        chunk = inside[start : start + self.page_size]
        more = start + self.page_size < len(inside)
        return httpx.Response(
            200,
            json={
                "data": chunk if self.refreshed else [],
                "has_more": more,
                "next_page": str(start + self.page_size) if more else None,
                "data_refreshed_at": self.refreshed,
            },
        )

    def _list(self, rows: list[dict[str, Any]], params: Any) -> httpx.Response:
        after = params.get("after_id")
        index = 0 if after is None else [r["id"] for r in rows].index(after) + 1
        chunk = rows[index : index + self.page_size]
        more = index + self.page_size < len(rows)
        return httpx.Response(
            200,
            json={
                "data": chunk,
                "has_more": more,
                "first_id": chunk[0]["id"] if chunk else None,
                "last_id": chunk[-1]["id"] if chunk else None,
            },
        )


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

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


@dataclass
class UsageSink:
    reports: list[UsageReport] = field(default_factory=list)

    async def emit(self, report: UsageReport) -> None:
        self.reports.append(report)

    def dump(self) -> str:
        return "".join(r.model_dump_json() for r in self.reports)

    def by_signal(self, signal: str) -> list[UsageReport]:
        return [r for r in self.reports if r.report_id.root.startswith(f"anthropic-{signal}-")]


@dataclass
class InventorySink:
    created: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    async def create(
        self, *, entity_kind: str, natural_key: str, attributes: Mapping[str, Any]
    ) -> bool:
        self.created.append((entity_kind, natural_key, dict(attributes)))
        return True

    def dump(self) -> str:
        return repr(self.created)


class _NoEvents:
    async def emit(self, *_: Any, **__: Any) -> None:
        raise AssertionError("not used by this connector")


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
            "connector_id": "anthropic-a",
            "connector_kind": "anthropic_claude",
            "domain_ids": [f"{cloud}:acme:neurosphere:domain:d1"],
            "settings": {} if settings is None else settings,
            "credential": cred or None,
            "enabled": True,
        }
    )


def pseudonym(vendor_user_id: str) -> str:
    digest = hashlib.sha256(vendor_user_id.encode("utf-8")).hexdigest()[:32]
    return f"commercial:acme:anthropic_claude:person:psn_{digest}"


def broker(*, present: bool = True) -> CredentialBroker:
    ref = CredentialRef(name="primary", vault_ref=SECRET_URI)
    values = {SECRET_URI: FAKE_KEY} if present else {}
    return CredentialBroker(StaticCredentialResolver(values), [ref])


def context(
    recorder: Recorder,
    *,
    cfg: ConnectorConfig | None = None,
    since: datetime | None = None,
    credentials: CredentialBroker | None = None,
    now: datetime = NOW,
) -> tuple[RunContext, UsageSink, InventorySink]:
    usage, inventory = UsageSink(), InventorySink()
    ctx = RunContext(
        config=cfg or config(),
        credentials=credentials or broker(),
        http=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
        usage=usage,
        inventory=inventory,
        events=_NoEvents(),  # type: ignore[arg-type]
        pseudonymize=pseudonym,
        clock=lambda: now,
        since=since,
    )
    return ctx, usage, inventory
