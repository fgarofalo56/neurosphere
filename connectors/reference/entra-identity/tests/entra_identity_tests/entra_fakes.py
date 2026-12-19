"""Fakes for the Entra identity connector tests: a recording transport over synthetic fixtures,
in-memory target source and sink, and a RunContext builder. No network, no real ids."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from neurosphere_connector import CredentialBroker, RunContext, TokenRefusedError
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.catalog.identity import IdentityObservation, IdentityTarget

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "graph_responses.json").read_text(encoding="utf-8")
)
NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
CLIENT = "00000000-0000-4000-8000-0000000000a1"
OBJECT = "00000000-0000-4000-8000-0000000000e1"
SCOPE = "/subscriptions/sub-synthetic-1/resourceGroups/rg-demo"
#: Built from fragments so no credential-shaped literal sits in the source.
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "0" * 16


def ident(n: int = 1, client: str | None = CLIENT) -> IdentityTarget:
    return IdentityTarget(
        identity_id=f"commercial:acme:entra:workload_identity:c-{n:032x}",
        identity_kind="service_principal",
        client_id=client,
        resource_id=None,
    )


@dataclass
class Targets:
    items: Sequence[IdentityTarget]

    async def targets(self) -> Sequence[IdentityTarget]:
        return list(self.items)


@dataclass
class Sink:
    records: list[IdentityObservation] = field(default_factory=list)

    async def record(self, observation: IdentityObservation) -> None:
        self.records.append(observation)


class Tokens:
    def __init__(self, refuse: bool = False) -> None:
        self.refuse = refuse
        self.asked: list[str] = []

    async def get(self, scope: str) -> SecretValue:
        self.asked.append(scope)
        if self.refuse:
            raise TokenRefusedError("connector_credential_unavailable")
        return SecretValue(FAKE_TOKEN)


Handler = Callable[[httpx.Request], httpx.Response]


def tenant(
    *, status: dict[str, int] | None = None, pages: int = 1, override: Handler | None = None
) -> Handler:
    """A synthetic tenant keyed by path suffix; ``status`` forces a code for a path fragment."""
    codes = status or {}

    def handle(request: httpx.Request) -> httpx.Response:
        if override is not None:
            return override(request)
        path = request.url.path
        for fragment, code in codes.items():
            if fragment in path:
                return httpx.Response(code, json={"error": {"message": "SYNTHETIC-BODY"}})
        if "servicePrincipals(appId=" in path:
            return httpx.Response(200, json=FIXTURES["service_principal"])
        if path.endswith("/appRoleAssignments"):
            body = dict(FIXTURES["app_role_assignments"])
            page = int(request.url.params.get("page", "1"))
            if page < pages:
                body["@odata.nextLink"] = f"{request.url.copy_with(query=None)}?page={page + 1}"
            return httpx.Response(200, json=body)
        if path.endswith("/oauth2PermissionGrants"):
            return httpx.Response(200, json=FIXTURES["oauth2_permission_grants"])
        if path.endswith("/roleManagement/directory/roleAssignments"):
            return httpx.Response(200, json=FIXTURES["directory_role_assignments"])
        if path.endswith("/providers/Microsoft.Authorization/roleAssignments"):
            return httpx.Response(200, json=FIXTURES["arm_role_assignments"])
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
            "connector_id": "entra-a",
            "connector_kind": "entra_identity",
            "domain_ids": [f"{cloud}:acme:neurosphere:domain:d1"],
            "settings": {"arm_scopes": SCOPE} if settings is None else settings,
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
    targets: Sequence[IdentityTarget] = (),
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
            else {"identity_targets": Targets(list(targets)), "identity_sink": out}
        ),
        tokens=tokens or Tokens(),
    )
    return ctx, out
