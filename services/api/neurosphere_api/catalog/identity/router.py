"""Catalog identity routes (PRP-118 item 5), mounted at ``/api/v1/catalog/identity`` (deprecated
alias ``/catalog/identity``).

| Method | Path                                   | Permission       | Audit operation          |
|--------|----------------------------------------|------------------|--------------------------|
| POST   | ``/domains/{domain}/run-as`` | ``catalog.curate`` | ``catalog.identity_declare`` |
| GET    | ``/domains/{domain}/subjects/{id}``    | ``data.read``    | ``catalog.identity_read`` |

Scope comes only from the server identity; the permission is rechecked on the path domain at
execution. The read record holds the domains read and the identity count only.
"""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Request, Response, status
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
from neurosphere_api.catalog.identity.models import (
    RunAsRequest,
    RunAsResponse,
    SubjectIdentityResponse,
)
from neurosphere_api.catalog.identity.service import (
    READ_OPERATION,
    RunAsService,
    subject_view,
)
from neurosphere_api.deprecation import register_with_alias
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]

PREFIX = "/api/v1/catalog/identity"
#: Deprecated alias for one release, like every catalog route.
ALIAS_PREFIX = "/catalog/identity"

CurateScope = Annotated[IdentityScope, Depends(require(Permission.CATALOG_CURATE))]
ReadAuditDep = Annotated[ReadAudit, Depends(audited_read(Permission.DATA_READ, READ_OPERATION))]
Repository = Annotated[CatalogRepository, Depends(get_repository)]
Audit = Annotated[AuditRepository, Depends(get_audit_repository)]
ClockDep = Annotated[Clock, Depends(get_clock)]
DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
EntityPath = Annotated[str, Path(min_length=1, max_length=512)]

_DECLARE_DESCRIPTION: Final = (
    "Declare the workload identity an agent, agent version, tool, service or MCP server runs as. "
    "The identity is named by kind and a client id (GUID) and/or an Azure resource id; its "
    "canonical id is derived from cloud, customer and the client id (or, without one, the "
    "resource id), so declaring it again reuses the entity. A new identity is created with "
    "discovery `declared`; an existing one is never changed here. The `runs_as` edge is declared "
    "and asserted on the subject's domain. The caller needs `catalog.curate` on the path domain "
    "(403 `domain_not_curatable`, rechecked at execution). A subject outside the caller's scope "
    "or the path domain is 404 `subject_not_found`; an id naming another cloud or customer is "
    "403 `scope_mismatch`; a subject type that cannot run as an identity is 422 "
    "`subject_type_not_allowed`; a malformed client or resource id is 422 "
    "`invalid_identity_ref`; an identity id registered outside the caller's scope is 409 "
    "`identity_not_in_scope`. Cloud, customer or domain keys in the body are ignored. A new edge "
    "answers 201, a repeat 200. Every refusal appends a denial record and stores nothing."
)
_READ_DESCRIPTION: Final = (
    "The run-as identities of one subject, each with its entitlements (who COULD access what: "
    "grant kind, role or permission, plane, access, source, first and last observed, end date) "
    "and its collection state (`collected`, `partial`, `not_collected`, `failed` with a reason). "
    "`not_collected` means unknown, never 'no access'. Entitlement targets outside the caller's "
    "scope are omitted entirely; `unmatched_targets` counts grants whose target is not a "
    "catalog entity. Needs `data.read` on the path domain; a subject that is missing, outside "
    "the caller's scope or in another domain is 404 `subject_not_found`. Each call appends one "
    "allowed-read audit record holding the domains read and the identity count only."
)


def build_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.post(
        "/domains/{domain}/run-as",
        response_model=RunAsResponse,
        status_code=status.HTTP_201_CREATED,
        summary="Declare a run-as identity",
        description=_DECLARE_DESCRIPTION,
    )
    async def declare_run_as(
        request: Request,
        response: Response,
        domain: DomainPath,
        body: RunAsRequest,
        scope: CurateScope,
        repository: Repository,
        audit: Audit,
        clock: ClockDep,
    ) -> RunAsResponse:
        result = await RunAsService(repository, audit, clock).declare(
            scope,
            domain,
            body,
            correlation_id=audit_correlation_id(correlation_id_of(request.scope)),
        )
        if not result.edge_created:
            response.status_code = status.HTTP_200_OK
        return RunAsResponse.model_validate(
            {
                "identity": result.identity,
                "edge": result.edge,
                "identity_created": result.identity_created,
                "edge_created": result.edge_created,
            }
        )

    @router.get(
        "/domains/{domain}/subjects/{entity_id}",
        response_model=SubjectIdentityResponse,
        summary="Run-as identities and entitlements of a subject",
        description=_READ_DESCRIPTION,
    )
    async def subject_identities(
        domain: DomainPath,
        entity_id: EntityPath,
        audit: ReadAuditDep,
        repository: Repository,
        clock: ClockDep,
    ) -> SubjectIdentityResponse:
        view = await subject_view(repository, audit.scope, domain, entity_id, now=clock())
        await audit.allowed(view.domain_ids, len(view.identities))
        return SubjectIdentityResponse.model_validate(view.model_dump())

    return router


def register(registry: RouterRegistry) -> None:
    register_with_alias(registry, build_router(), prefix=PREFIX, alias_prefix=ALIAS_PREFIX)
