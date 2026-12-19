"""Customer label routes (PRP-120 item 5), mounted at ``/api/v1/catalog/labels`` (deprecated alias
``/catalog/labels``).

* GET  ``/domains/{domain}/status``: ``data.read``, audit ``catalog.label_status``
* GET  ``/domains/{domain}/mappings``, ``/unmapped``: ``data.read``, audit
  ``catalog.label_mappings_read``
* PUT  ``/domains/{domain}/mappings/{id}``: ``catalog.curate``, audit
  ``catalog.label_mapping_replace``

Scope comes only from the server identity. The mapping write is steward-only, ``If-Match``
guarded and audited; the permission is rechecked on the path domain at execution.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Header, Path, Request, Response, status
from neurosphere_core.audit import AuditRepository
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.scope import IdentityScope

from neurosphere_api.audit.router import get_audit_repository
from neurosphere_api.authz import require
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.catalog.curation.router import audit_correlation_id
from neurosphere_api.catalog.curation.service import Clock
from neurosphere_api.catalog.dependencies import get_clock, get_repository
from neurosphere_api.catalog.labels.models import (
    MappingList,
    MappingPut,
    MappingView,
    StatusResponse,
    UnmappedList,
)
from neurosphere_api.catalog.labels.service import (
    MAPPINGS_READ_OPERATION,
    STATUS_OPERATION,
    CoverageConnections,
    LabelAdminService,
    label_repository,
)
from neurosphere_api.deprecation import register_with_alias
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]

PREFIX = "/api/v1/catalog/labels"
#: Deprecated alias for one release, like every catalog route.
ALIAS_PREFIX = "/catalog/labels"

CurateScope = Annotated[IdentityScope, Depends(require(Permission.CATALOG_CURATE))]
StatusAudit = Annotated[ReadAudit, Depends(audited_read(Permission.DATA_READ, STATUS_OPERATION))]
MappingsAudit = Annotated[
    ReadAudit, Depends(audited_read(Permission.DATA_READ, MAPPINGS_READ_OPERATION))
]
Repository = Annotated[CatalogRepository, Depends(get_repository)]
Audit = Annotated[AuditRepository, Depends(get_audit_repository)]
ClockDep = Annotated[Clock, Depends(get_clock)]
DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
MappingPath = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
IfMatch = Annotated[str | None, Header(alias="If-Match", min_length=1, max_length=300)]

_STATUS_DESCRIPTION: Final = (
    "How far customer labels reach in one domain: per system (Purview, Unity Catalog) connected, "
    "partial or not connected, with the reason, assets matched out of assets in scope, labels no "
    "mapping covers, the last successful read and known limits. Purview is retiring (end of "
    "support 2027-11-12) and Government has no label support, shown as not connected. Needs "
    "`data.read` on the path domain. `connected` never means the data is classified correctly."
)
_MAPPINGS_DESCRIPTION: Final = (
    "The label mappings of one domain: each maps customer labels of one system to NeuroSphere "
    "sensitivity categories and, optionally, a classification. Needs `data.read` on the path "
    "domain; an unreadable domain is 404."
)
_UNMAPPED_DESCRIPTION: Final = (
    "Customer labels seen on the domain's assets that no mapping covers, with the number of "
    "assets carrying each. Unmapped labels never change an effective value. Needs `data.read`."
)
_PUT_DESCRIPTION: Final = (
    "Create or replace one label mapping. A create sends no `If-Match` (409 `admin_config_exists` "
    "if the id exists); a replace sends the stored ETag in `If-Match` (422 "
    "`precondition_required` without it, 409 `admin_config_modified` when it changed). The "
    "caller needs `catalog.curate` on the path domain (403 `domain_not_curatable`, rechecked at "
    "execution). Cloud, customer and domain keys in the body are ignored. Every write and every "
    "refusal is audited."
)


def build_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    def service(
        request: Request, repository: CatalogRepository, audit: AuditRepository, clock: Clock
    ) -> LabelAdminService:
        return LabelAdminService(
            label_repository(request), repository, audit, clock, CoverageConnections(request)
        )

    @router.get(
        "/domains/{domain}/status",
        response_model=StatusResponse,
        summary="Customer label coverage",
        description=_STATUS_DESCRIPTION,
    )
    async def label_status(
        request: Request,
        domain: DomainPath,
        audit: StatusAudit,
        repository: Repository,
        trail: Audit,
        clock: ClockDep,
    ) -> StatusResponse:
        result = await service(request, repository, trail, clock).status(audit.scope, domain)
        await audit.allowed([domain], len(result.systems))
        return result

    @router.get(
        "/domains/{domain}/mappings",
        response_model=MappingList,
        summary="Label mappings of a domain",
        description=_MAPPINGS_DESCRIPTION,
    )
    async def list_mappings(
        request: Request,
        domain: DomainPath,
        audit: MappingsAudit,
        repository: Repository,
        trail: Audit,
        clock: ClockDep,
    ) -> MappingList:
        items = await service(request, repository, trail, clock).mappings(audit.scope, domain)
        await audit.allowed([domain], len(items))
        return MappingList(items=items)

    @router.get(
        "/domains/{domain}/unmapped",
        response_model=UnmappedList,
        summary="Customer labels no mapping covers",
        description=_UNMAPPED_DESCRIPTION,
    )
    async def list_unmapped(
        request: Request,
        domain: DomainPath,
        audit: MappingsAudit,
        repository: Repository,
        trail: Audit,
        clock: ClockDep,
    ) -> UnmappedList:
        items, truncated = await service(request, repository, trail, clock).unmapped(
            audit.scope, domain
        )
        await audit.allowed([domain], len(items))
        return UnmappedList(items=items, truncated=truncated)

    @router.put(
        "/domains/{domain}/mappings/{mapping_id}",
        response_model=MappingView,
        summary="Create or replace a label mapping",
        description=_PUT_DESCRIPTION,
    )
    async def put_mapping(
        request: Request,
        response: Response,
        domain: DomainPath,
        mapping_id: MappingPath,
        body: MappingPut,
        scope: CurateScope,
        repository: Repository,
        trail: Audit,
        clock: ClockDep,
        if_match: IfMatch = None,
    ) -> MappingView:
        view, created = await service(request, repository, trail, clock).replace(
            scope,
            domain,
            mapping_id,
            body,
            if_match=if_match,
            actor=scope.to_contract().principal.principal_id.root,
            correlation_id=audit_correlation_id(correlation_id_of(request.scope)),
        )
        response.headers["ETag"] = view.etag if view.etag.startswith('"') else f'"{view.etag}"'
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return view

    return router


def register(registry: RouterRegistry) -> None:
    register_with_alias(registry, build_router(), prefix=PREFIX, alias_prefix=ALIAS_PREFIX)
