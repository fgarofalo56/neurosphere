"""Harness for the PRP-76 item 4 tests: the catalog API plus the undeclared-agents and
completeness routers, and builders for telemetry drafts, agent versions and owned_by edges."""

from __future__ import annotations

import asyncio
from typing import Any

from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    PREFIX,
    Api,
    agent_doc,
    agent_id,
    example,
    make_api,
)
from neurosphere_api.catalog import build_router
from neurosphere_api.catalog.undeclared import (
    build_completeness_router,
    build_undeclared_router,
)
from neurosphere_contracts.catalog.v1.owned_by import OwnedByRelation

UNDECLARED = f"{PREFIX}/undeclared-agents"
COMPLETENESS = f"{PREFIX}/completeness"
OWNER = f"{NS}:foundry:owner:team"

__all__ = [
    "COMPLETENESS",
    "UNDECLARED",
    "draft_doc",
    "make_undeclared_api",
    "owned_by_edge",
    "put_edges",
    "version_doc",
]


def make_undeclared_api() -> Api:
    return make_api(
        routers={
            PREFIX: build_router(),
            UNDECLARED: build_undeclared_router(),
            COMPLETENESS: build_completeness_router(),
        }
    )


def draft_doc(name: str, domain: str = FINANCE, **patch: Any) -> dict[str, Any]:
    """A telemetry-discovered draft agent (the shape the projection writes)."""
    raw = agent_doc(name, domain)
    raw.update(
        lifecycle_status="draft",
        attributes={"discovered_from": "telemetry", "discovery_rule": "span-agent-invoke"},
    )
    raw.update(patch)
    return raw


def version_doc(
    name: str, agent: str, semver: str | None = "1.0.0", domain: str = FINANCE
) -> dict[str, Any]:
    raw = example("agent_version.minimal-and-typical.json")
    raw.update(
        id=f"{NS}:foundry:agent_version:{name}",
        agent_id=agent_id(agent),
        domain_id=domain,
        version_label="v1",
    )
    if semver is None:
        raw.pop("semver", None)
    else:
        raw["semver"] = semver
    return raw


def owned_by_edge(name: str, agent: str, domain: str = FINANCE, **patch: Any) -> OwnedByRelation:
    raw = example("owned_by.asserted.json")
    raw.update(
        id=f"{NS}:neurosphere:owned_by:{name}",
        source_id=agent_id(agent),
        target_id=OWNER,
        domain_id=domain,
        version=1,
        etag="caller-etag",
    )
    raw.update(patch)
    return OwnedByRelation.model_validate(raw)


def put_edges(api: Api, *edges: Any) -> None:
    """Store edges of any relation (the harness helper is typed for invokes only)."""

    async def run() -> None:
        from catalog_api_helpers import STEWARD_BOTH  # pyright: ignore[reportMissingImports]

        scope = await api.scope_of(STEWARD_BOTH)
        for edge in edges:
            await api.repo.put_edge(scope, edge, None)

    asyncio.run(run())
