"""Viewport route (PRP-18 item 2), mounted at ``/api/v1/map``.

| Method | Path                              | Permission    |
|--------|-----------------------------------|---------------|
| GET    | ``/domains/{domain_id}/viewport`` | ``data.read`` |
| GET    | ``/domains/{domain_id}/search``   | ``data.read`` |
| GET    | ``/domains/{domain_id}/neighborhood/{node_id}`` | ``data.read`` |
| POST   | ``/domains/{domain_id}/impact``   | ``data.read`` |

The viewport takes repeatable ``node_type``, ``tag``, ``environment``, ``cloud`` and ``health``
filters (an unknown value is 422 ``invalid_filter``); ``search`` scans the whole in-scope domain
server-side and returns a bounded list; ``neighborhood`` returns one node and its direct
neighbours. A node that is missing, out of scope or in another domain is the same 404.

The path ``{domain_id}`` is the addressed resource and the authorization TARGET: ``require``
checks ``data.read`` on exactly that domain against the scope derived from the bearer token, so a
caller outside the domain gets 403 and a policy-store outage 503. ``customer_id`` comes only from
the derived ``IdentityScope``. ``node_budget`` and ``edge_budget`` can only lower the server
ceilings (2000 nodes; the configured edge ceiling): a larger request is clamped, not rejected.

Nothing is cached in-process, so a revoked or narrowed scope can never be served a wider cached
view; any future cache must be keyed by ``scope_cache_key``.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query
from neurosphere_core.aggregates import AggregateReader
from neurosphere_core.auth.scope import Permission, PrincipalPseudonymizer
from neurosphere_core.catalog import CatalogRepository, GraphQuery
from neurosphere_core.catalog.graph.access import AccessEngine
from neurosphere_core.errors import NotFoundError

from neurosphere_api.authz import domain_from_path
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.map.dependencies import (
    DEFAULT_EDGE_BUDGET,
    DEFAULT_NODE_BUDGET,
    Clock,
    ViewportLimits,
    get_access_engine,
    get_aggregate_reader,
    get_clock,
    get_graph,
    get_limits,
    get_map_settings,
    get_pseudonymizer,
    get_repository,
)
from neurosphere_api.map.impact import build_impact
from neurosphere_api.map.models import (
    ImpactRequest,
    ImpactResponse,
    SearchResponse,
    ViewportResponse,
)
from neurosphere_api.map.search import MAX_QUERY_LENGTH, MAX_SEARCH_LIMIT, search_domain
from neurosphere_api.map.service import build_neighborhood, build_viewport, parse_filters
from neurosphere_api.map.settings import MapSettings
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/map"


def _read(operation: str) -> object:
    """``data.read`` on the addressed domain plus an allowed-read record (PRP-83): the domain and
    the result count only, never a filter, search term or node id."""
    return Depends(audited_read(Permission.DATA_READ, operation, domain_from_path("domain_id")))


ViewportAudit = Annotated[ReadAudit, _read("map.viewport")]
SearchAudit = Annotated[ReadAudit, _read("map.search")]
NeighborhoodAudit = Annotated[ReadAudit, _read("map.neighborhood")]
ImpactAudit = Annotated[ReadAudit, _read("map.impact")]
Engine = Annotated[AccessEngine, Depends(get_access_engine)]
Graph = Annotated[GraphQuery, Depends(get_graph)]
Repository = Annotated[CatalogRepository, Depends(get_repository)]
Reader = Annotated[AggregateReader, Depends(get_aggregate_reader)]
Pseudonymizer = Annotated[PrincipalPseudonymizer, Depends(get_pseudonymizer)]
Now = Annotated[Clock, Depends(get_clock)]
Limits = Annotated[ViewportLimits, Depends(get_limits)]
Settings = Annotated[MapSettings, Depends(get_map_settings)]
DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
ClusterParam = Annotated[str | None, Query(max_length=128)]
CursorParam = Annotated[str | None, Query(max_length=2048)]
# No upper bound on purpose: an oversized request is clamped by the server, never trusted.
NodeBudget = Annotated[int, Query(ge=1)]
EdgeBudget = Annotated[int, Query(ge=1)]
# Filter values are validated against the allowlists in ``parse_filters`` (422 invalid_filter);
# the list bound only stops an absurd query string.
FilterValues = Annotated[list[str] | None, Query(max_length=32)]
SearchText = Annotated[str, Query(max_length=MAX_QUERY_LENGTH)]
SearchLimit = Annotated[int, Query(ge=1, le=MAX_SEARCH_LIMIT)]
NodePath = Annotated[str, Path(min_length=1, max_length=512)]


def build_router() -> APIRouter:
    router = APIRouter(tags=["map"])

    @router.get("/domains/{domain_id}/viewport", response_model=ViewportResponse)
    async def get_viewport(
        domain_id: DomainPath,
        audit: ViewportAudit,
        graph: Graph,
        repository: Repository,
        reader: Reader,
        pseudonymizer: Pseudonymizer,
        clock: Now,
        limits: Limits,
        cluster_id: ClusterParam = None,
        cursor: CursorParam = None,
        node_budget: NodeBudget = DEFAULT_NODE_BUDGET,
        edge_budget: EdgeBudget = DEFAULT_EDGE_BUDGET,
        node_type: FilterValues = None,
        tag: FilterValues = None,
        environment: FilterValues = None,
        cloud: FilterValues = None,
        health: FilterValues = None,
    ) -> ViewportResponse:
        filters = parse_filters(
            node_type=node_type, tag=tag, environment=environment, cloud=cloud, health=health
        )
        result = await build_viewport(
            scope=audit.scope,
            domain_id=domain_id,
            cluster_id=cluster_id,
            cursor=cursor,
            node_budget=node_budget,
            edge_budget=edge_budget,
            repository=repository,
            graph=graph,
            reader=reader,
            pseudonymizer=pseudonymizer,
            clock=clock,
            limits=limits,
            filters=filters,
        )
        await audit.allowed([domain_id], len(result.nodes))
        return result

    @router.get("/domains/{domain_id}/search", response_model=SearchResponse)
    async def search(
        domain_id: DomainPath,
        audit: SearchAudit,
        graph: Graph,
        repository: Repository,
        reader: Reader,
        pseudonymizer: Pseudonymizer,
        clock: Now,
        limits: Limits,
        settings: Settings,
        q: SearchText = "",
        limit: SearchLimit = 20,
        node_type: FilterValues = None,
        tag: FilterValues = None,
        environment: FilterValues = None,
        cloud: FilterValues = None,
        health: FilterValues = None,
    ) -> SearchResponse:
        filters = parse_filters(
            node_type=node_type, tag=tag, environment=environment, cloud=cloud, health=health
        )
        found = await search_domain(
            scope=audit.scope,
            domain_id=domain_id,
            q=q,
            limit=limit,
            filters=filters,
            repository=repository,
            graph=graph,
            reader=reader,
            pseudonymizer=pseudonymizer,
            clock=clock,
            limits=limits,
            settings=settings,
        )
        await audit.allowed([domain_id], len(found.matches))
        return found

    @router.get("/domains/{domain_id}/neighborhood/{node_id:path}", response_model=ViewportResponse)
    async def get_neighborhood(
        domain_id: DomainPath,
        node_id: NodePath,
        audit: NeighborhoodAudit,
        graph: Graph,
        repository: Repository,
        reader: Reader,
        pseudonymizer: Pseudonymizer,
        clock: Now,
        limits: Limits,
        node_budget: NodeBudget = DEFAULT_NODE_BUDGET,
        edge_budget: EdgeBudget = DEFAULT_EDGE_BUDGET,
    ) -> ViewportResponse:
        result = await build_neighborhood(
            scope=audit.scope,
            domain_id=domain_id,
            node_id=node_id,
            node_budget=node_budget,
            edge_budget=edge_budget,
            repository=repository,
            graph=graph,
            reader=reader,
            pseudonymizer=pseudonymizer,
            clock=clock,
            limits=limits,
        )
        if result is None:
            # Missing, out of scope and other-domain nodes share one body.
            raise NotFoundError("node not found", reason="node_not_found")
        await audit.allowed([domain_id], len(result.nodes))
        return result

    @router.post("/domains/{domain_id}/impact", response_model=ImpactResponse)
    async def post_impact(
        domain_id: DomainPath,
        body: ImpactRequest,
        audit: ImpactAudit,
        engine: Engine,
        graph: Graph,
        repository: Repository,
        reader: Reader,
        pseudonymizer: Pseudonymizer,
        clock: Now,
        limits: Limits,
        settings: Settings,
    ) -> ImpactResponse:
        result = await build_impact(
            scope=audit.scope,
            domain_id=domain_id,
            node_id=body.node_id,
            max_depth=body.max_depth,
            budget=body.budget,
            engine=engine,
            repository=repository,
            graph=graph,
            reader=reader,
            pseudonymizer=pseudonymizer,
            clock=clock,
            limits=limits,
            settings=settings,
        )
        if result is None:
            # Missing, unreadable and other-domain nodes share the neighbourhood route's 404.
            raise NotFoundError("node not found", reason="node_not_found")
        await audit.allowed([domain_id], sum(len(level.nodes) for level in result.levels))
        return result

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
