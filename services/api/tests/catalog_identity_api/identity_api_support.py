"""Harness for the PRP-118 identity route tests: the catalog API harness with the identity router
mounted at its real prefix, seeded subjects and synthetic identity ids (no real tenant ids)."""

from __future__ import annotations

import asyncio
from typing import Any

from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    PREFIX,
    STEWARD_BOTH,
    Api,
    agent_doc,
    agent_id,
    example,
    make_api,
    owner_doc,
)
from neurosphere_api.catalog import build_router
from neurosphere_api.catalog.identity import build_router as build_identity_router
from neurosphere_core.catalog import EdgeFilter
from neurosphere_core.catalog.protocol import RelationTypeName
from neurosphere_core.paging import PageRequest

__all__ = [
    "CLIENT",
    "IDENTITY",
    "RESOURCE",
    "body",
    "denial_reasons",
    "edges",
    "grounding_doc",
    "read",
    "run_as",
    "seeded",
]

IDENTITY = "/api/v1/catalog/identity"
CLIENT = "00000000-0000-4000-8000-0000000000a1"
RESOURCE = (
    "/subscriptions/sub-synthetic-1/resourceGroups/rg-demo/providers/"
    "Microsoft.ManagedIdentity/userAssignedIdentities/bot-mi"
)


def grounding_doc(name: str, domain: str = FINANCE, **patch: Any) -> dict[str, Any]:
    raw = example("grounding_source.minimal-and-typical.json")
    raw.update(id=f"{NS}:foundry:grounding_source:{name}", domain_id=domain, display_name=name)
    raw.update(patch)
    return raw


def seeded() -> Api:
    api = make_api(routers={PREFIX: build_router(), IDENTITY: build_identity_router()})
    api.seed(
        agent_doc("bot", FINANCE),
        agent_doc("opsbot", OPERATIONS),
        grounding_doc("docs"),
        owner_doc("team", FINANCE),
    )
    return api


def body(subject: str | None = None, **over: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "subject_id": subject or agent_id("bot"),
        "identity_kind": "managed_identity_user",
        "client_id": CLIENT,
    }
    out.update(over)
    return out


def run_as(api: Api, who: str | None, payload: Any, domain: str = FINANCE) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.post(f"{IDENTITY}/domains/{domain}/run-as", json=payload, headers=headers)


def read(api: Api, who: str | None, entity_id: str, domain: str = FINANCE) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.get(f"{IDENTITY}/domains/{domain}/subjects/{entity_id}", headers=headers)


def edges(api: Api, node: str, relation: RelationTypeName = "runs_as") -> list[Any]:
    async def run() -> list[Any]:
        scope = await api.scope_of(STEWARD_BOTH)
        page = await api.repo.list_edges_by_node(
            scope, node, "both", EdgeFilter(relation_types=[relation]), PageRequest(page_size=100)
        )
        return list(page.items)

    return asyncio.run(run())


def denial_reasons(api: Api, chain: str = "contoso.finance") -> list[str]:
    records = asyncio.run(api.audit_records(chain))
    return [r.denial.reason for r in records if r.kind == "denied" and r.denial is not None]
