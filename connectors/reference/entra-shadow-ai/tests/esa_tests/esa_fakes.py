"""Fakes for the entra-shadow-ai tests: a Graph stand-in over synthetic payloads, an in-memory usage
sink and a RunContext builder. No network. Every GUID is built at run time (uuid5), so no
GUID-shaped literal sits in the source."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from neurosphere_connector import CredentialBroker, RunContext, TokenRefusedError
from neurosphere_connector.vault import SecretValue
from neurosphere_connector_entra_shadow_ai.signals import shipped_known_apps
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.estate.v1.usage_report import UsageReport

NOW = datetime(2026, 12, 19, 10, 30, tzinfo=UTC)
#: The day before NOW: the only day a run with ``since`` = SINCE reads.
SINCE = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "0" * 16
_NS = uuid.UUID(int=126)


def guid(name: str) -> str:
    return str(uuid.uuid5(_NS, name))


SHIPPED = shipped_known_apps()
APP = SHIPPED.apps[0]  # security-copilot-portal
OTHER_APP = SHIPPED.apps[1]
UNKNOWN_APP = guid("an-app-that-is-not-on-the-list")
ADDED_APP = guid("customer-added-app")
TENANT = guid("tenant")

#: Strings that must never leave collect (person data in the synthetic payloads).
MARKERS = (
    "SYNTHETIC-PERSON-NAME",
    "synthetic.person@example.test",
    "198.51.100.23",
    "SYNTHETIC-DEVICE-LAPTOP",
    "SYNTHETIC-CITY",
    FAKE_TOKEN,
)


def person(n: int) -> str:
    return guid(f"person-{n}")


def sign_in(app_id: str, user: int, when: datetime, *, error: int = 0) -> dict[str, Any]:
    """A sign-in object with the documented fields, person fields filled with synthetic data."""
    return {
        "id": guid(f"signin-{app_id}-{user}-{when.isoformat()}-{error}"),
        "createdDateTime": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "appId": app_id,
        "appDisplayName": "SYNTHETIC-APP-DISPLAY",
        "resourceId": guid("resource"),
        "userId": person(user),
        "userPrincipalName": "synthetic.person@example.test",
        "userDisplayName": f"SYNTHETIC-PERSON-NAME {user}",
        "ipAddress": "198.51.100.23",
        "location": {"city": "SYNTHETIC-CITY", "countryOrRegion": "ZZ"},
        "deviceDetail": {"displayName": "SYNTHETIC-DEVICE-LAPTOP", "operatingSystem": "x"},
        "status": {"errorCode": error, "failureReason": "SYNTHETIC-REASON"},
    }


def day_sign_ins(app_id: str, users: int, per_user: int = 2) -> list[dict[str, Any]]:
    at = SINCE + timedelta(hours=9)
    return [
        sign_in(app_id, u, at + timedelta(minutes=k)) for u in range(users) for k in range(per_user)
    ]


def grant(kind: str, principal: int | None = None) -> dict[str, Any]:
    return {
        "id": guid(f"grant-{kind}-{principal}"),
        "clientId": guid("client"),
        "consentType": kind,
        "principalId": person(principal) if principal is not None else None,
        "resourceId": guid("resource"),
        "scope": "User.Read",
    }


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
    reports: list[UsageReport] = field(default_factory=lambda: [])

    async def emit(self, report: UsageReport) -> None:
        self.reports.append(report)

    def dump(self) -> str:
        return "".join(r.model_dump_json() for r in self.reports)

    def by_key(self) -> dict[str, UsageReport]:
        return {r.report_id.root: r for r in self.reports}


Handler = Callable[[httpx.Request], httpx.Response]


def graph(
    *,
    sign_ins: list[dict[str, Any]] | None = None,
    sign_in_status: int = 200,
    pages: int = 1,
    endless: bool = False,
    grants: dict[str, list[dict[str, Any]]] | None = None,
    sp_status: int = 200,
    next_host: str | None = None,
) -> Handler:
    """A Graph stand-in. ``grants`` maps an application id to its grant objects; an application
    without an entry has no service principal (404)."""
    items = sign_ins if sign_ins is not None else []
    by_app = grants or {}
    chunks = [items[i::pages] for i in range(pages)] if pages > 1 else [items]

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method != "GET":
            return httpx.Response(405)
        if path.endswith("/auditLogs/signIns"):
            if sign_in_status != 200:
                return httpx.Response(sign_in_status, json={"error": {"message": "SYNTHETIC"}})
            page = int(request.url.params.get("$skiptoken", "0"))
            body: dict[str, Any] = {"value": chunks[page] if page < len(chunks) else []}
            if endless or page + 1 < len(chunks):
                host = next_host or request.url.host
                body["@odata.nextLink"] = (
                    f"https://{host}{path}?$skiptoken={page + 1}"  # synthetic paging link
                )
            return httpx.Response(200, json=body)
        if "servicePrincipals(appId=" in path:
            if sp_status != 200:
                return httpx.Response(sp_status)
            app_id = path.split("'")[1]
            if app_id not in by_app:
                return httpx.Response(404)
            return httpx.Response(200, json={"id": guid(f"sp-{app_id}"), "appId": app_id})
        if path.endswith("/oauth2PermissionGrants"):
            sp = path.split("/")[-2]
            for app_id, rows in by_app.items():
                if guid(f"sp-{app_id}") == sp:
                    return httpx.Response(200, json={"value": rows})
            return httpx.Response(404)
        return httpx.Response(404)

    return handle


@dataclass
class Recorder:
    handler: Handler
    requests: list[httpx.Request] = field(default_factory=lambda: [])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    @property
    def hosts(self) -> set[str]:
        return {r.url.host for r in self.requests}

    def count(self, suffix: str) -> int:
        return sum(1 for r in self.requests if r.url.path.endswith(suffix))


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
            "connector_id": "esa-a",
            "connector_kind": "entra_shadow_ai",
            "domain_ids": [f"{cloud}:acme:neurosphere:domain:d1"],
            "settings": settings or {},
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


def _no_pseudonyms(vendor_user_id: str) -> str:
    del vendor_user_id
    raise AssertionError("person ids are never pseudonymised or stored by this connector")


def context(
    recorder: Recorder,
    *,
    sink: UsageSink | None = None,
    tokens: Tokens | None = None,
    cfg: ConnectorConfig | None = None,
    since: datetime | None = SINCE,
    now: datetime = NOW,
) -> tuple[RunContext, UsageSink]:
    out = sink or UsageSink()
    ctx = RunContext(
        config=cfg or config(),
        credentials=CredentialBroker(_NoResolver()),
        http=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
        usage=out,
        inventory=_Unused(),  # type: ignore[arg-type]
        events=_Unused(),  # type: ignore[arg-type]
        pseudonymize=_no_pseudonyms,
        clock=lambda: now,
        since=since,
        tokens=tokens or Tokens(),
    )
    return ctx, out
