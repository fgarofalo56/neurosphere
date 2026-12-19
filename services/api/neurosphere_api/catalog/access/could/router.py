"""``POST /api/v1/catalog/access/could`` (PRP-119 item 4); alias ``/catalog/access/could``.

| Method | Path      | Permission    | Audit operation       |
|--------|-----------|---------------|-----------------------|
| POST   | (the prefix) | ``data.read`` | ``catalog.could_access`` |

Scope comes only from the server identity; the body has no customer, cloud or domain-scope field,
and ``domain_ids`` narrows within the scope. The allowed-read audit record holds the domains read
and the result count, never ids, names or filter values. A ``CouldQueryError`` is an
``InvalidSchemaError`` (422) carrying its reason code in ``reason``.

Every answer is partial by design (``coverage.data_plane_statement``): rows are entitlements
NeuroSphere collected, never a statement that nobody else holds access.
"""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.catalog.graph.entitlement_access import (
    CouldAccessEngine,
    CouldBudget,
    CouldQuery,
    CouldResult,
)
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.catalog.access.could.models import (
    CouldAssetView,
    CouldBoundView,
    CouldBudgetIn,
    CouldCoverageView,
    CouldRequest,
    CouldResponse,
    CouldRowView,
)
from neurosphere_api.catalog.access.models import AccessLabelCoverage
from neurosphere_api.catalog.dependencies import get_repository
from neurosphere_api.catalog.labels.service import label_resolver
from neurosphere_api.deprecation import register_with_alias
from neurosphere_api.routers import RouterRegistry

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]

PREFIX = "/api/v1/catalog/access/could"
ALIAS_PREFIX = "/catalog/access/could"

CouldAudit = Annotated[
    ReadAudit, Depends(audited_read(Permission.DATA_READ, "catalog.could_access"))
]
Repository = Annotated[CatalogRepository, Depends(get_repository)]

_DESCRIPTION: Final = (
    "Which in-scope agents, tools, services and MCP servers could use the selected data assets "
    "through the entitlements of their run-as identities (who could), beside the observed "
    "reads and writes of the access query (who did). Each row names the identity, the "
    "entitlement (grant kind, role or permission, access, plane, scope, source, last observed), "
    "the asset and the tier that decided its sensitivity, and a did flag that says whether "
    "observed reads or writes show use in the window (null when unknown). The answer is always "
    "partial: coverage lists identities by collection state, subjects with no run-as identity, "
    "the planes collected and the freshness, and states that permissions inside data services "
    "are mostly not collected. With no identity collected the response carries coverage and no "
    "rows, which is not the same as no one. A truncated result is partial: truncated_reason says "
    "which bound stopped the walk. Only in-scope assets, identities and subjects appear, and a "
    "hidden or rejected edge never counts. Scope comes only from the caller's identity; "
    "domain_ids narrows within it. Each call appends one allowed-read audit record holding the "
    "domains read and the result count only."
)


def get_could_engine(repository: Repository, request: Request) -> CouldAccessEngine:
    """The engine over the catalog repository, with customer labels when available."""
    return CouldAccessEngine(repository, labels=label_resolver(request))


Engine = Annotated[CouldAccessEngine, Depends(get_could_engine)]


def to_could_budget(budget: CouldBudgetIn | None) -> CouldBudget | None:
    """A missing budget keeps the engine's ceilings; values can only lower them there."""
    if budget is None:
        return None
    return CouldBudget(
        max_assets=budget.max_assets, max_rows=budget.max_rows, timeout_ms=budget.timeout_ms
    )


def _response(result: CouldResult) -> CouldResponse:
    label = result.label_coverage
    return CouldResponse(
        rows=[CouldRowView.model_validate(r.model_dump(mode="json")) for r in result.rows],
        assets=[CouldAssetView.model_validate(a.model_dump()) for a in result.assets],
        unassessed_assets=(
            None
            if result.unassessed_assets is None
            else [CouldAssetView.model_validate(a.model_dump()) for a in result.unassessed_assets]
        ),
        unassessed_count=result.unassessed_count,
        truncated=result.truncated,
        truncated_reason=result.truncated_reason,
        assets_scanned=result.assets_scanned,
        bound=CouldBoundView.model_validate(result.bound.model_dump()),
        coverage=CouldCoverageView.model_validate(result.coverage.model_dump()),
        label_coverage=(
            None
            if label is None
            else AccessLabelCoverage.model_validate(
                {
                    "state": label.state,
                    "systems": [s.model_dump(mode="json") for s in label.systems],
                }
            )
        ),
    )


def _read_domains(scope: IdentityScope, requested: list[str] | None) -> list[str]:
    """In-scope domains read; requested ids outside the scope were never read, so not recorded."""
    readable = scope.allowed_domains
    return [d for d in requested if d in readable] if requested else list(readable)


def build_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.post(
        "",
        response_model=CouldResponse,
        summary="Who could access these data assets",
        description=_DESCRIPTION,
    )
    async def who_could(body: CouldRequest, audit: CouldAudit, engine: Engine) -> CouldResponse:
        query = CouldQuery(
            asset_ids=body.asset_ids,
            classifications=body.classifications,
            sensitivity_categories=body.sensitivity_categories,
            domain_ids=body.domain_ids,
            min_access=body.min_access,
            plane=body.plane,
            include_unassessed=body.include_unassessed,
            did_window_days=body.did_window_days,
            budget=to_could_budget(body.budget),
        )
        result = await engine.who_could(audit.scope, query)
        response = _response(result)
        await audit.allowed(_read_domains(audit.scope, body.domain_ids), len(result.rows))
        return response

    return router


def register(registry: RouterRegistry) -> None:
    register_with_alias(registry, build_router(), prefix=PREFIX, alias_prefix=ALIAS_PREFIX)
