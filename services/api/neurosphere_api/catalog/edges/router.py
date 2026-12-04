"""Catalog edge-assertion route (PRP-76 item 3), mounted at ``/api/v1/catalog/edge-assertions``
(deprecated alias ``/catalog/edge-assertions``).

| Method | Path   | Permission       | Audit operation       |
|--------|--------|------------------|-----------------------|
| POST   | ``""`` | ``catalog.curate`` | ``catalog.edge_assert`` |

Scope comes only from the server identity. The relation must be ``owned_by``, ``reads`` or
``writes`` with the entity types the allowlist names; ``catalog.curate`` must hold on the SOURCE
entity's domain and the target must be readable. Refusals are reason-coded (422/403/404), write a
denial record and store nothing. A new edge answers 201, a repeat of an existing one 200 with
``created`` false and the edge unchanged.
"""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request, Response, status
from neurosphere_core.audit import AuditRepository
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.scope import IdentityScope

from neurosphere_api.audit.router import get_audit_repository
from neurosphere_api.authz import require
from neurosphere_api.catalog.curation.router import audit_correlation_id
from neurosphere_api.catalog.curation.service import Clock
from neurosphere_api.catalog.dependencies import get_clock, get_repository
from neurosphere_api.catalog.edges.models import EdgeAssertionRequest, EdgeAssertionResponse
from neurosphere_api.catalog.edges.service import EdgeAssertionService
from neurosphere_api.deprecation import register_with_alias
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]

PREFIX = "/api/v1/catalog/edge-assertions"
#: Deprecated alias for one release, like every catalog route.
ALIAS_PREFIX = "/catalog/edge-assertions"

CurateScope = Annotated[IdentityScope, Depends(require(Permission.CATALOG_CURATE))]
Repository = Annotated[CatalogRepository, Depends(get_repository)]
Audit = Annotated[AuditRepository, Depends(get_audit_repository)]
ClockDep = Annotated[Clock, Depends(get_clock)]

_DESCRIPTION: Final = (
    "Assert one declared edge: `owned_by` (agent, tool, service, model deployment or grounding "
    "source to an owner), `reads` or `writes` (agent to grounding source). Any other relation or "
    "entity type is 422 with a reason code (`relation_not_allowed`, `source_type_not_allowed`, "
    "`target_type_not_allowed`, `invalid_entity_id`). An id naming another cloud or customer is "
    "403 `scope_mismatch`. The caller needs `catalog.curate` on the source entity's domain (403 "
    "`domain_not_curatable`); a source or target that is missing or outside the caller's scope is "
    "404 `source_not_found` or `target_not_found`. The edge id is deterministic, the provenance "
    "method is `declared`, the status `asserted`, and the evidence id `declared:<correlation>`. "
    "Asserting an edge that already exists returns it unchanged with `created` false (200); a new "
    "edge is 201. Every refusal appends a denial record and stores nothing."
)


def build_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.post(
        "",
        response_model=EdgeAssertionResponse,
        status_code=status.HTTP_201_CREATED,
        summary="Assert a declared catalog edge",
        description=_DESCRIPTION,
    )
    async def assert_edge(
        request: Request,
        response: Response,
        body: EdgeAssertionRequest,
        scope: CurateScope,
        repository: Repository,
        audit: Audit,
        clock: ClockDep,
    ) -> EdgeAssertionResponse:
        service = EdgeAssertionService(repository, audit, clock)
        result = await service.assert_edge(
            scope,
            body,
            correlation_id=audit_correlation_id(correlation_id_of(request.scope)),
        )
        if not result.created:
            response.status_code = status.HTTP_200_OK
        return EdgeAssertionResponse.model_validate(
            {"edge": result.edge, "created": result.created}
        )

    return router


def register(registry: RouterRegistry) -> None:
    register_with_alias(registry, build_router(), prefix=PREFIX, alias_prefix=ALIAS_PREFIX)
