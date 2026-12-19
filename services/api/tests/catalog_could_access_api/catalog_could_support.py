"""A two-domain entitlement world for the who-could route tests (synthetic ``contoso`` ids).

FINANCE holds asset ``customers`` (pii) and agent ``fin-a1`` running as identity ``wi-fin``, which
is entitled to ``customers`` (a read grant and an admin grant). OPERATIONS holds asset ``ledger``
(pii) and agent ``ops-b1`` running as identity ``wi-ops``, entitled to ``ledger``. VIEWER reads
FINANCE only. ``fin-a1`` has an observed read of ``customers`` inside the window.
"""

from __future__ import annotations

from typing import Any

from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from neurosphere_core.catalog.repo.documents import parse_edge
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    World,
    agent_doc,
    agent_id,
    example,
    make_world,
)

__all__ = [
    "COULD",
    "COULD_ALIAS",
    "asset_id",
    "build_world",
    "identity_id",
]

COULD = "/api/v1/catalog/access/could"
COULD_ALIAS = "/catalog/access/could"
NS = "commercial:contoso"
STAMP = "2026-12-01T08:00:00Z"
COLLECTED: dict[str, Any] = {
    "entitlement_collection": "collected",
    "entitlement_collected_at": "2026-12-18T08:00:00Z",
    "entitlement_planes": "azure_rbac",
}


def asset_id(name: str) -> str:
    return f"{NS}:foundry:grounding_source:{name}"


def identity_id(name: str) -> str:
    return f"{NS}:entra:workload_identity:{name}"


def _asset(name: str, domain: str) -> dict[str, Any]:
    raw = example("grounding_source.sensitivity-residency.json")
    raw.update(
        id=asset_id(name),
        domain_id=domain,
        display_name=f"Asset {name}",
        version=1,
        etag="caller-etag",
        tags=[],
        environment="unknown",
        contains_personal_data=True,
        sensitivity_categories=["pii"],
        residency_region="westeurope",
        classification="restricted",
    )
    return raw


def _identity(name: str, domain: str, attributes: dict[str, Any]) -> dict[str, Any]:
    raw = example("workload_identity.managed-identity-user.json")
    raw.update(
        id=identity_id(name),
        domain_id=domain,
        customer_id="contoso",
        client_id=None,
        resource_id=None,
        discovery="discovered",
        display_name=f"Identity {name}",
        version=1,
        etag="e",
        attributes=attributes,
    )
    return raw


def _edge(name: str, source: str, target: str, domain: str, example_name: str, **patch: Any) -> Any:
    raw = example(example_name)
    raw.update(
        id=f"{NS}:neurosphere:{name}",
        source_id=source,
        target_id=target,
        domain_id=domain,
        customer_id="contoso",
        version=1,
        etag="e",
        first_observed=STAMP,
        last_observed=STAMP,
    )
    raw.update(patch)
    return parse_edge(raw)


def build_world(*, collected: bool = True) -> World:
    world = make_world()
    attrs = COLLECTED if collected else {}
    world.seed(
        agent_doc("fin-a1", FINANCE),
        agent_doc("ops-b1", OPERATIONS),
        _asset("customers", FINANCE),
        _asset("ledger", OPERATIONS),
        _identity("wi-fin", FINANCE, attrs),
        _identity("wi-ops", OPERATIONS, attrs),
    )
    world.seed_edges(
        _edge(
            "runs_as:fin",
            agent_id("fin-a1"),
            identity_id("wi-fin"),
            FINANCE,
            "runs_as.agent-version.json",
        ),
        _edge(
            "runs_as:ops",
            agent_id("ops-b1"),
            identity_id("wi-ops"),
            OPERATIONS,
            "runs_as.agent-version.json",
        ),
        _edge(
            "entitled_to:fin",
            identity_id("wi-fin"),
            asset_id("customers"),
            FINANCE,
            "entitled_to.two-entitlements.json",
        ),
        _edge(
            "entitled_to:ops",
            identity_id("wi-ops"),
            asset_id("ledger"),
            OPERATIONS,
            "entitled_to.two-entitlements.json",
        ),
        _edge(
            "reads:fin",
            agent_id("fin-a1"),
            asset_id("customers"),
            FINANCE,
            "reads.inferred.json",
            last_observed="2026-12-18T00:00:00Z",
        ),
    )
    return world
