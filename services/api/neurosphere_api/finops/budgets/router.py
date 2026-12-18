"""Budget status routes (PRP-115 items 3 and 5), mounted at ``/api/v1/finops/budgets``.

| Method | Path                         | Permission                                   |
|--------|------------------------------|----------------------------------------------|
| GET    | ``""``                       | ``data.read`` (per budget domain)            |
| GET    | ``/{budget_id}/status``      | ``data.read`` on the budget's domain         |

Both return the shared evaluation (``neurosphere_core.finops.budget_eval``): spent, percent, a
labelled run-rate projection, coverage and a not-evaluable reason. ``customer_id`` comes only from
the derived scope. The route guard is ``data.read`` somewhere; the per-budget domain check is in
``service`` (a budget the caller may not read is absent from the list and a 404 on a status read,
with a denial recorded).

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Request
from neurosphere_core.auth.scope import Permission
from neurosphere_core.ledger import LedgerStore
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz import AuthzState, get_authz_state, require
from neurosphere_api.finops.budgets import service
from neurosphere_api.finops.budgets.models import BudgetStatusPage, BudgetStatusView
from neurosphere_api.finops.dependencies import Clock, get_clock, get_ledger_store
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/finops/budgets"

ReadScope = Annotated[IdentityScope, Depends(require(Permission.DATA_READ))]
State = Annotated[AuthzState, Depends(get_authz_state)]
Store = Annotated[LedgerStore, Depends(get_ledger_store)]
Now = Annotated[Clock, Depends(get_clock)]
BudgetPath = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
Limit = Annotated[int, Query(ge=1, le=service.MAX_PAGE)]
Cursor = Annotated[str | None, Query(max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]


def build_router() -> APIRouter:
    router = APIRouter(tags=["finops-budgets"])

    @router.get("", response_model=BudgetStatusPage)
    async def list_budget_statuses(
        request: Request,
        scope: ReadScope,
        state: State,
        store: Store,
        clock: Now,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> BudgetStatusPage:
        return await service.list_statuses(
            request, state, store, scope, clock(), limit=limit, cursor=cursor
        )

    @router.get("/{budget_id}/status", response_model=BudgetStatusView)
    async def get_budget_status(
        request: Request,
        budget_id: BudgetPath,
        scope: ReadScope,
        state: State,
        store: Store,
        clock: Now,
    ) -> BudgetStatusView:
        return await service.read_status(request, state, store, scope, budget_id, clock())

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
