"""Product success-metric routes (PRP-134 item 5), mounted at ``/api/v1/metrics/product``.

| Method | Path                | Permission                          |
|--------|---------------------|-------------------------------------|
| GET    | ``/domains/{domain}`` | ``data.read`` on the domain       |
| GET    | ``/customer``       | ``config.manage``, customer level   |

The domain route returns the recommendation acceptance rate and the agent metadata completeness.
The customer route returns copilot weekly active users and copilot answer time: usage is not
bound to a domain, so it needs the customer-level permission (a miss is 403 and a denial record).
The permission is checked before anything is read, so a caller who is refused learns nothing about
what exists. ``customer_id`` comes only from the derived scope.

Every block is a measurement with its numerator, denominator, window, source and a printed "how
measured" text; the original PRD figure is shown as a target, and nothing is graded. The customer
route never returns a principal id, a digest or a conversation id, and no route lists or ranks
people. Allowed reads write one audit record (``metrics.product_read``) with the domain (or none)
and the block count.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Request
from neurosphere_core.auth.scope import Permission
from neurosphere_core.product_metrics import min_group
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions import require_customer_control
from neurosphere_api.authz import domain_from_path
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.metrics.product import service
from neurosphere_api.metrics.product.dependencies import ProductMetricsPlane, get_plane
from neurosphere_api.metrics.product.models import CustomerProductMetrics, DomainProductMetrics
from neurosphere_api.routers import RouterRegistry

__all__ = ["OPERATION_READ", "PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/metrics/product"
OPERATION_READ: Final = "metrics.product_read"

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
DomainAudit = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.DATA_READ, OPERATION_READ, domain_from_path("domain"))),
]
CustomerScope = Annotated[
    IdentityScope, Depends(require_customer_control(Permission.CONFIG_MANAGE))
]
Plane = Annotated[ProductMetricsPlane, Depends(get_plane)]
Days = Annotated[int, Query(ge=1, le=366)]


def build_router() -> APIRouter:
    router = APIRouter(tags=["product-metrics"])

    @router.get("/domains/{domain}", response_model=DomainProductMetrics)
    async def domain_metrics(
        request: Request,
        domain: DomainPath,
        audit: DomainAudit,
        plane: Plane,
        days: Days = 30,
    ) -> DomainProductMetrics:
        now = plane.clock()
        blocks = await service.domain_blocks(request, audit.scope, domain, plane, now, days=days)
        await audit.allowed([domain], len(blocks))
        return DomainProductMetrics(domain_id=domain, generated_at=now, blocks=blocks)

    @router.get("/customer", response_model=CustomerProductMetrics)
    async def customer_metrics(
        request: Request, scope: CustomerScope, plane: Plane
    ) -> CustomerProductMetrics:
        now = plane.clock()
        blocks = await service.customer_blocks(request, scope, plane, now)
        await ReadAudit(scope=scope, operation=OPERATION_READ, request=request).allowed(
            [], len(blocks)
        )
        return CustomerProductMetrics(generated_at=now, min_group=min_group(), blocks=blocks)

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
