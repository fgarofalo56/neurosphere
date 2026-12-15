"""Estate coverage route, mounted at ``/api/v1/admin/sources/coverage`` (PRP-117 item 4).

| Method | Path | Who                                   |
|--------|------|---------------------------------------|
| GET    | ``/``| customer-level ``config.manage`` only |

The customer comes from the caller's scope, never from the request. A caller without the
permission, with another customer's scope or with a domain-level admin role only gets 403 and a
denial record from ``require_customer_control``; a plane that is not configured is 503
``admin_coverage_unconfigured`` after authorization.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends
from neurosphere_core.auth.scope import Permission
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions.customer_control import require_customer_control
from neurosphere_api.admin.sources.coverage.models import CoveragePage
from neurosphere_api.admin.sources.coverage.service import (
    CoveragePlane,
    get_plane,
    read_coverage,
)

__all__ = ["PREFIX", "build_router"]

PREFIX: Final = "/api/v1/admin/sources/coverage"

ControlScope = Annotated[IdentityScope, Depends(require_customer_control(Permission.CONFIG_MANAGE))]
Plane = Annotated[CoveragePlane, Depends(get_plane)]

_DESCRIPTION: Final = (
    "What each installed estate connector covers and how fresh it is. Rows come from the "
    "customer's active connector configurations and the installed connectors: a config with a "
    "status shows it, one never run is `awaiting_first_run`, a switched-off one is `disabled`, a "
    "connector with no config is `not_built` (with its reason) or `not_configured`. A run state "
    "whose last run is older than three intervals (at least two hours) is `stale` with reason "
    "`connector_runner_not_reporting`. Statuses of retired configurations are not listed. "
    "Unknown values are null, never 0. Customer-level `config.manage` only."
)


def build_router() -> APIRouter:
    router = APIRouter(tags=["admin-coverage"])

    @router.get("", response_model=CoveragePage, description=_DESCRIPTION)
    async def estate_coverage(scope: ControlScope, plane: Plane) -> CoveragePage:
        return await read_coverage(plane, scope.customer_id)

    return router
