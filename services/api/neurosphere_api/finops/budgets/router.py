"""Budget status routes (PRP-115 items 3 and 5), mounted at ``/api/v1/finops/budgets``.

| Method | Path                         | Permission                                   |
|--------|------------------------------|----------------------------------------------|
| GET    | ``""``                       | ``data.read`` (per budget domain)            |
| GET    | ``/{budget_id}/status``      | ``data.read`` on the budget's domain         |
| POST   | ``/{budget_id}/cutoff-proposal`` | ``action.propose`` on the budget's domain |

The POST drafts a ``budget_cap_change`` intent through the one action plane (see ``proposal``);
it never applies anything.

Both return the shared evaluation (``neurosphere_core.finops.budget_eval``): spent, percent, a
labelled run-rate projection, coverage and a not-evaluable reason. ``customer_id`` comes only from
the derived scope. The route guard is ``data.read`` somewhere; the per-budget domain check is in
``service`` (a budget the caller may not read is absent from the list and a 404 on a status read,
with a denial recorded).

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from neurosphere_core.auth.scope import Permission
from neurosphere_core.ledger import LedgerStore
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions.common import audit_correlation_id
from neurosphere_api.actions.dependencies import ActionPlane, get_action_plane
from neurosphere_api.actions.models import ActionView
from neurosphere_api.authz import AuthzState, get_authz_state, require
from neurosphere_api.finops.budgets import proposal, service
from neurosphere_api.finops.budgets.models import BudgetStatusPage, BudgetStatusView
from neurosphere_api.finops.dependencies import Clock, get_clock, get_ledger_store
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/finops/budgets"

ReadScope = Annotated[IdentityScope, Depends(require(Permission.DATA_READ))]
ProposeScope = Annotated[IdentityScope, Depends(require(Permission.ACTION_PROPOSE))]
Plane = Annotated[ActionPlane, Depends(get_action_plane)]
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

    @router.post(
        "/{budget_id}/cutoff-proposal",
        response_model=ActionView,
        response_model_exclude_unset=True,
        status_code=201,
    )
    async def propose_cutoff(
        request: Request,
        response: Response,
        budget_id: BudgetPath,
        body: proposal.CutoffProposalBody,
        scope: ProposeScope,
        state: State,
        plane: Plane,
        store: Store,
        clock: Now,
    ) -> ActionView:
        view, created = await proposal.propose_cutoff_change(
            request,
            state,
            plane,
            store,
            scope,
            budget_id,
            body,
            clock(),
            audit_correlation_id(correlation_id_of(request.scope)),
        )
        if not created:
            response.status_code = 200
        return view

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
