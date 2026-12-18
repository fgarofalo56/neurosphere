"""Tool-call guard routes, mounted at ``/api/v1/governance/enforcement/tools`` (PRP-113).

Paths are under ``/domains/{domain}`` (``D``); the permission is checked in ``{domain}``:

| Method | Path                         | Permission         |
|--------|------------------------------|--------------------|
| GET    | ``D/bindings``               | ``govpolicy.read`` |
| GET    | ``D/decisions/summary``      | ``govpolicy.read`` |

Read-only. ``bindings`` lists the domain's ``tool_call``, ``mcp_server`` and ``mcp_client``
bindings with the guard's decisions at each point over the last 24 hours; ``decisions/summary``
counts decisions by effect, point and tool in the domain. Neither carries a tool argument. Modes
change only through PRP-108's ``enforcement_mode_change`` action.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Request
from neurosphere_core.auth.scope import Permission

from neurosphere_api.authz import domain_from_path
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.governance.enforcement.tools.models import (
    ToolBindingList,
    ToolDecisionSummary,
)
from neurosphere_api.governance.enforcement.tools.service import ToolGuardReadService
from neurosphere_api.governance.enforcement.tools.state import tool_guards
from neurosphere_api.governance.policy.deps import Plane
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/governance/enforcement/tools"

_DOMAIN = domain_from_path("domain")

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
BindingListRead = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.GOVPOLICY_READ, "govtools.binding_list", _DOMAIN)),
]
SummaryRead = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.GOVPOLICY_READ, "govtools.decision_summary", _DOMAIN)),
]


def _service(request: Request, plane: Plane) -> ToolGuardReadService:
    return ToolGuardReadService(plane.bindings, tool_guards(request.app.state), plane.clock)


Service = Annotated[ToolGuardReadService, Depends(_service)]


def build_router() -> APIRouter:
    router = APIRouter(tags=["governance-enforcement"])

    @router.get("/domains/{domain}/bindings", response_model=ToolBindingList)
    async def list_tool_guard_bindings(
        domain: DomainPath, audit: BindingListRead, service: Service
    ) -> ToolBindingList:
        result = await service.list_bindings(audit.scope, domain)
        await audit.allowed([domain], len(result.items))
        return result

    @router.get("/domains/{domain}/decisions/summary", response_model=ToolDecisionSummary)
    async def get_tool_guard_decision_summary(
        domain: DomainPath, audit: SummaryRead, service: Service
    ) -> ToolDecisionSummary:
        result = service.summary(audit.scope, domain)
        await audit.allowed([domain], len(result.items))
        return result

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
