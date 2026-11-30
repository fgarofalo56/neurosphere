"""Domain-scoped approval API. All writes are shared action drafts."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions.dependencies import ActionPlane, get_action_plane
from neurosphere_api.actions.models import ActionView
from neurosphere_api.authz import domain_from_path, require
from neurosphere_api.catalog.dependencies import get_repository
from neurosphere_api.governance.policy.deps import GovernancePolicyPlane, get_plane
from neurosphere_api.middleware import correlation_id_of

from .models import ApprovalStatus, PendingApprovals, SubmitBody, SuspendBody
from .service import ApprovalService

Propose = Annotated[
    IdentityScope, Depends(require(Permission.ACTION_PROPOSE, domain_from_path("domain")))
]
Read = Annotated[IdentityScope, Depends(require(Permission.DATA_READ, domain_from_path("domain")))]


def get_service(
    repository: Annotated[CatalogRepository, Depends(get_repository)],
    actions: Annotated[ActionPlane, Depends(get_action_plane)],
    governance: Annotated[GovernancePolicyPlane, Depends(get_plane)],
) -> ApprovalService:
    return ApprovalService(repository, actions, governance)


Service = Annotated[ApprovalService, Depends(get_service)]


def build_router() -> APIRouter:
    router = APIRouter(tags=["catalog-approvals"])

    @router.post(
        "/domains/{domain}/agent-versions/{entity_id:path}/submit", response_model=ActionView
    )
    async def submit(
        request: Request,
        response: Response,
        domain: str,
        entity_id: str,
        body: SubmitBody,
        scope: Propose,
        service: Service,
    ) -> ActionView:
        view, created = await service.submit(
            scope,
            domain,
            entity_id,
            body,
            "corr-" + correlation_id_of(request.scope).replace("-", ""),
        )
        response.status_code = 201 if created else 200
        return view

    @router.post(
        "/domains/{domain}/agent-versions/{entity_id:path}/suspend", response_model=ActionView
    )
    async def suspend(
        request: Request,
        response: Response,
        domain: str,
        entity_id: str,
        body: SuspendBody,
        scope: Propose,
        service: Service,
    ) -> ActionView:
        view, created = await service.suspend(
            scope,
            domain,
            entity_id,
            body,
            "corr-" + correlation_id_of(request.scope).replace("-", ""),
        )
        response.status_code = 201 if created else 200
        return view

    @router.get("/domains/{domain}/pending", response_model=PendingApprovals)
    async def pending(
        domain: str,
        scope: Read,
        service: Service,
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> PendingApprovals:
        return await service.pending(scope, domain, cursor=cursor, limit=limit)

    @router.get("/domains/{domain}/agent-versions/{entity_id:path}", response_model=ApprovalStatus)
    async def status(domain: str, entity_id: str, scope: Read, service: Service) -> ApprovalStatus:
        return await service.status(scope, domain, entity_id)

    return router
