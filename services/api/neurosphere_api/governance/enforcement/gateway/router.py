"""Gateway enforcement routes, mounted at ``/api/v1/governance/enforcement/gateway`` (PRP-112).

Paths are under ``/domains/{domain}`` (``D``); the permission is checked in ``{domain}``:

| Method | Path                                   | Permission           |
|--------|----------------------------------------|----------------------|
| GET    | ``D/bindings``                         | ``govpolicy.read``   |
| GET    | ``D/bindings/{binding_id}``            | ``govpolicy.read``   |
| POST   | ``D/bindings/{binding_id}/apply``      | ``action.propose``   |
| POST   | ``D/bindings/{binding_id}/remove``     | ``action.propose``   |
| POST   | ``D/bindings/{binding_id}/record``     | ``govpolicy.manage`` |
| POST   | ``D/bindings/{binding_id}/check``      | ``govpolicy.manage`` |

``apply`` and ``remove`` DRAFT a ``gateway_policy_apply`` intent (201 new, 200 replayed) with the
connector's dry-run diff; approval, execution, verify and rollback belong to the action plane and
the executor worker. ``record`` sets the binding ``state`` from a verified intent; ``check``
dry-runs. No route writes ``mode`` or touches a gateway (``service.py``).

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions.dependencies import ActionPlane, get_action_plane
from neurosphere_api.actions.models import ActionView
from neurosphere_api.authz import domain_from_path, require
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.gateway.dependencies import STATE_ATTRIBUTE, GatewayPlane
from neurosphere_api.governance.enforcement.gateway.models import (
    BindingApplyBody,
    BindingCheckBody,
    BindingCheckView,
    BindingRecordBody,
    BindingRemoveBody,
    EnforcementBindingList,
    EnforcementBindingView,
)
from neurosphere_api.governance.enforcement.gateway.service import GatewayEnforcementService
from neurosphere_api.governance.policy.deps import Plane
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/governance/enforcement/gateway"

_DOMAIN = domain_from_path("domain")
_SLUG = r"^[a-z0-9][a-z0-9._-]{0,63}$"
_BINDING = r"^b-[0-9a-f]{32}$"

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
BindingPath = Annotated[str, Path(pattern=_BINDING)]
Point = Literal["gateway", "tool_call", "mcp_server", "mcp_client", "sdk", "budget", "registration"]

ManageScope = Annotated[IdentityScope, Depends(require(Permission.GOVPOLICY_MANAGE, _DOMAIN))]
ProposeScope = Annotated[IdentityScope, Depends(require(Permission.ACTION_PROPOSE, _DOMAIN))]
BindingListRead = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.GOVPOLICY_READ, "govgateway.binding_list", _DOMAIN)),
]
BindingRead = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.GOVPOLICY_READ, "govgateway.binding_read", _DOMAIN)),
]
Actions = Annotated[ActionPlane, Depends(get_action_plane)]


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


def _service(request: Request, plane: Plane) -> GatewayEnforcementService:
    """The gateway registry and the catalog are optional: without them nothing is drafted."""
    state = request.app.state
    gateways = getattr(state, STATE_ATTRIBUTE, None)
    catalog = getattr(state, "catalog_repository", None)
    return GatewayEnforcementService(
        plane,
        gateways=gateways if isinstance(gateways, GatewayPlane) else None,
        catalog=catalog if isinstance(catalog, CatalogRepository) else None,
    )


Service = Annotated[GatewayEnforcementService, Depends(_service)]


def build_router() -> APIRouter:
    router = APIRouter(tags=["governance-enforcement"])

    @router.get("/domains/{domain}/bindings", response_model=EnforcementBindingList)
    async def list_enforcement_bindings(
        domain: DomainPath,
        audit: BindingListRead,
        service: Service,
        policy_id: Annotated[str | None, Query(pattern=_SLUG)] = None,
        point: Annotated[Point | None, Query()] = None,
    ) -> EnforcementBindingList:
        result = await service.list_bindings(audit.scope, domain, point=point, policy_id=policy_id)
        await audit.allowed([domain], len(result.items))
        return result

    @router.get("/domains/{domain}/bindings/{binding_id}", response_model=EnforcementBindingView)
    async def get_enforcement_binding(
        domain: DomainPath, binding_id: BindingPath, audit: BindingRead, service: Service
    ) -> EnforcementBindingView:
        result = await service.get_binding(audit.scope, domain, binding_id)
        await audit.allowed([domain], 1)
        return result

    @router.post(
        "/domains/{domain}/bindings/{binding_id}/apply",
        response_model=ActionView,
        response_model_exclude_unset=True,
        status_code=status.HTTP_201_CREATED,
    )
    async def draft_gateway_apply(
        request: Request,
        response: Response,
        domain: DomainPath,
        binding_id: BindingPath,
        body: BindingApplyBody,
        scope: ProposeScope,
        service: Service,
        actions: Actions,
    ) -> ActionView:
        view, created = await service.draft_apply(
            actions,
            scope,
            domain,
            binding_id,
            rollout=body.rollout,
            gateway_id=body.gateway_id,
            idempotency_key=body.idempotency_key,
            channel=body.channel,
            correlation_id=_correlation(request),
        )
        if not created:
            response.status_code = status.HTTP_200_OK
        return view

    @router.post(
        "/domains/{domain}/bindings/{binding_id}/remove",
        response_model=ActionView,
        response_model_exclude_unset=True,
        status_code=status.HTTP_201_CREATED,
    )
    async def draft_gateway_remove(
        request: Request,
        response: Response,
        domain: DomainPath,
        binding_id: BindingPath,
        body: BindingRemoveBody,
        scope: ProposeScope,
        service: Service,
        actions: Actions,
    ) -> ActionView:
        view, created = await service.draft_remove(
            actions,
            scope,
            domain,
            binding_id,
            gateway_id=body.gateway_id,
            idempotency_key=body.idempotency_key,
            channel=body.channel,
            correlation_id=_correlation(request),
        )
        if not created:
            response.status_code = status.HTTP_200_OK
        return view

    @router.post(
        "/domains/{domain}/bindings/{binding_id}/record", response_model=EnforcementBindingView
    )
    async def record_gateway_apply(
        request: Request,
        domain: DomainPath,
        binding_id: BindingPath,
        body: BindingRecordBody,
        scope: ManageScope,
        service: Service,
        actions: Actions,
    ) -> EnforcementBindingView:
        return await service.record(
            actions, scope, domain, binding_id, body.intent_id, _correlation(request)
        )

    @router.post("/domains/{domain}/bindings/{binding_id}/check", response_model=BindingCheckView)
    async def check_gateway_binding(
        request: Request,
        domain: DomainPath,
        binding_id: BindingPath,
        body: BindingCheckBody,
        scope: ManageScope,
        service: Service,
        actions: Actions,
    ) -> BindingCheckView:
        del body
        return await service.check(actions, scope, domain, binding_id, _correlation(request))

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
