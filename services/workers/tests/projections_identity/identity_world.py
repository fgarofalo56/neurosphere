"""A connector-runner world with the real entra_identity connector and binding (fakes only).

The vendor is a synthetic tenant behind ``httpx.MockTransport`` that records every request; the
managed identity is a fake credential factory. No network and no real ids.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from connector_runner_role.connector_runner_support import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    DOMAIN,
    OTHER_DOMAIN,
    World,
    run_once,
)
from neurosphere_connector_entra_identity import DESCRIPTOR
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.catalog.identity import runs_as_edge_id, workload_identity_id
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_workers.connector_runner import BindingDiscovery, RunnerPorts
from neurosphere_workers.projections.identity import BINDING

__all__ = [
    "CLIENT",
    "CUSTOMER",
    "DOMAIN",
    "FAKE_TOKEN",
    "OTHER_DOMAIN",
    "SCOPE",
    "IdentityWorld",
    "Tenant",
]

_VALID = (
    Path(__file__).resolve().parents[4] / "packages/contracts/schemas/catalog/v1/examples/valid"
)
CLIENT = "00000000-0000-4000-8000-0000000000a1"
OBJECT = "00000000-0000-4000-8000-0000000000e1"
RESOURCE_SP = "00000000-0000-4000-8000-0000000000f1"
SCOPE = "/subscriptions/sub-synthetic-1/resourceGroups/rg-demo"
BLOB_READER = "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "1" * 16


def _example(name: str) -> dict[str, Any]:
    return json.loads((_VALID / name).read_text(encoding="utf-8"))


class Tenant:
    """Synthetic Graph and ARM answers; tests edit ``arm_roles`` and ``app_roles`` between runs."""

    def __init__(self) -> None:
        self.arm_roles: list[tuple[str, str]] = [(BLOB_READER, SCOPE)]
        self.app_roles: list[str] = ["00000000-0000-4000-8000-0000000000c1"]
        self.status: dict[str, int] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        for fragment, code in self.status.items():
            if fragment in path:
                return httpx.Response(code, json={"error": "SYNTHETIC-BODY"})
        if "servicePrincipals(appId=" in path:
            return httpx.Response(200, json={"id": OBJECT, "displayName": "SYNTHETIC-NAME"})
        if path.endswith("/appRoleAssignments"):
            items = [{"appRoleId": r, "resourceId": RESOURCE_SP} for r in self.app_roles]
            return httpx.Response(200, json={"value": items})
        if path.endswith("/providers/Microsoft.Authorization/roleAssignments"):
            items = [
                {
                    "properties": {
                        "roleDefinitionId": (
                            "/subscriptions/sub-synthetic-1/providers/"
                            f"Microsoft.Authorization/roleDefinitions/{role}"
                        ),
                        "scope": at,
                    }
                }
                for role, at in self.arm_roles
            ]
            return httpx.Response(200, json={"value": items})
        return httpx.Response(404)


class _Access:
    def __init__(self) -> None:
        self.token = FAKE_TOKEN
        self.expires_on = 4_102_444_800  # 2100-01-01


class _Credential:
    def get_token(self, *_scopes: str) -> _Access:
        return _Access()

    def close(self) -> None:
        return None


class IdentityWorld(World):
    """``World`` plus the real descriptor, binding, fake tenant and fake managed identity."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.tenant = Tenant()
        self.http = self.tenant
        self.credential_ok = True

    def ports(self) -> RunnerPorts:
        def factory(_authority: str, _client: str | None, /) -> _Credential:
            if not self.credential_ok:
                raise RuntimeError(f"no token {FAKE_TOKEN}")
            return _Credential()

        return dataclasses.replace(super().ports(), credential_factory=factory)

    def config(
        self, *, settings: dict[str, Any] | None = None, credential: dict[str, Any] | None = None
    ) -> ConnectorConfig:
        return ConnectorConfig.model_validate(
            {
                "schema_version": "1.0.0",
                "connector_id": "entra-a",
                "connector_kind": "entra_identity",
                "domain_ids": [DOMAIN],
                "settings": {"arm_scopes": SCOPE} if settings is None else settings,
                "credential": {"kind": "managed_identity"} if credential is None else credential,
                "enabled": True,
            }
        )

    async def run(self, config: ConnectorConfig | None = None) -> None:
        runner = self.runner(
            [DESCRIPTOR],
            [config or self.config()],
            bindings=BindingDiscovery(found={"entra_identity": BINDING}),
        )
        await run_once(runner)

    # -- seeding ------------------------------------------------------------------------

    async def add(self, doc: dict[str, Any]) -> Any:
        entity = parse_entity(doc)
        return await self.catalog.create_entity(await self.scopes.get(), entity)

    async def seed(self, client: str = CLIENT, domain: str = DOMAIN) -> dict[str, str]:
        """An agent version declared to run as ``client``, plus two grounding sources."""
        version = _example("agent_version.minimal-and-typical.json")
        version.update(
            id=f"commercial:{CUSTOMER}:foundry:agent_version:bot/v1",
            agent_id=f"commercial:{CUSTOMER}:foundry:agent:bot",
            customer_id=CUSTOMER,
            domain_id=domain,
            version=1,
            etag="e",
            approval=None,
        )
        ident = _example("workload_identity.managed-identity-user.json")
        identity_id = workload_identity_id("commercial", CUSTOMER, client_id=client)
        ident.update(
            id=identity_id,
            customer_id=CUSTOMER,
            domain_id=domain,
            client_id=client,
            resource_id=None,
            discovery="declared",
            source_connector_id=None,
            version=1,
            etag="e",
        )
        await self.add(version)
        await self.add(ident)
        ids = {"version": version["id"], "identity": identity_id}
        for name, ref in (
            ("inside", f"{SCOPE}/providers/x/y/in"),
            ("elsewhere", "/subscriptions/o"),
        ):
            doc = _example("grounding_source.external-labels.json")
            doc.update(
                id=f"commercial:{CUSTOMER}:foundry:grounding_source:{name}",
                customer_id=CUSTOMER,
                domain_id=domain,
                version=1,
                etag="e",
                resource_ref=ref,
            )
            await self.add(doc)
            ids[name] = doc["id"]
        edge = _example("runs_as.agent-version.json")
        edge.update(
            id=runs_as_edge_id("commercial", CUSTOMER, version["id"], identity_id),
            source_id=version["id"],
            target_id=identity_id,
            customer_id=CUSTOMER,
            domain_id=domain,
            provenance={
                "method": "declared",
                "source_id": "neurosphere-declared",
                "recorded_at": "2026-12-01T08:00:00Z",
            },
            version=1,
            etag="e",
        )
        await self.catalog.put_edge(await self.scopes.get(), parse_edge(edge), None)
        ids["runs_as"] = edge["id"]
        return ids

    async def identity(self, identity_id: str) -> Any:
        return await self.catalog.get_entity(await self.scopes.get(), identity_id)

    async def entitlement_edges(self, identity_id: str) -> list[Any]:
        from neurosphere_core.catalog.protocol import EdgeFilter
        from neurosphere_core.paging import PageRequest

        page = await self.catalog.list_edges_by_node(
            await self.scopes.get(),
            identity_id,
            "out",
            EdgeFilter(relation_types=["entitled_to"]),
            PageRequest(page_size=200),
        )
        return list(page.items)


def attrs(entity: Any) -> dict[str, Any]:
    raw = entity.attributes
    raw = getattr(raw, "root", raw) or {}
    return {k: getattr(v, "root", v) for k, v in raw.items()}


Handler = Callable[[httpx.Request], httpx.Response]
