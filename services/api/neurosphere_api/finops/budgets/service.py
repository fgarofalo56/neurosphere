"""Reads behind the budget status routes (PRP-115 item 3).

One computation serves the routes and the worker: ``neurosphere_core.finops.budget_eval``.

Scope: the customer comes only from the derived ``IdentityScope``. A caller needs ``data.read`` on
the BUDGET'S domain (the route itself only checks "somewhere"); a budget in a domain the caller
cannot read is left out of the list and answers a status read exactly like an unknown id (404
``budget_not_found``, the denial recorded), so its existence does not leak. The check is
``permits`` on the stored domain id, an exact match on the canonical id, so every other customer,
cloud and domain is denied.

Failure: a missing admin store or ledger store is a 503 with a reason code (never a 500 and never
an empty "all clear"); a stored budget that does not parse is skipped and logged by reason.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Final

from fastapi import Request
from neurosphere_contracts.admin.v1.budget import SpendBudget
from neurosphere_core.admin.platform.budgets import BudgetAdmin
from neurosphere_core.auth.scope import Permission, permits
from neurosphere_core.errors import DependencyTransientError, NotFoundError
from neurosphere_core.finops.budget_eval import BudgetStatus, evaluate_budget
from neurosphere_core.ledger import LedgerStore
from neurosphere_core.ledger.service import StoreLedgerReader
from neurosphere_core.scope import IdentityScope

from neurosphere_api.admin.platform.service import PlatformAdminPlane
from neurosphere_api.audit.access import now_of, record_denial
from neurosphere_api.authz import AuthzState
from neurosphere_api.finops.budgets.models import BudgetStatusPage, BudgetStatusView

__all__ = [
    "BUDGETS_UNCONFIGURED",
    "BUDGET_NOT_FOUND",
    "MAX_PAGE",
    "SCAN_LIMIT",
    "list_statuses",
    "load_budget",
    "may_read",
    "read_status",
    "status_for",
]

BUDGET_NOT_FOUND: Final = "budget_not_found"
BUDGETS_UNCONFIGURED: Final = "budgets_unconfigured"
SCAN_LIMIT: Final = 500
MAX_PAGE: Final = 100
_LOG: Final = logging.getLogger("neurosphere.api.finops.budgets")
_ADVISORY_CLOUD: Final = "government"


def budgets_admin(request: Request) -> BudgetAdmin:
    plane = getattr(request.app.state, "admin_platform", None)
    if not isinstance(plane, PlatformAdminPlane):
        _LOG.warning(
            "budgets not read",
            extra={"event": "finops.budgets.unconfigured", "reason": BUDGETS_UNCONFIGURED},
        )
        raise DependencyTransientError(
            "budget storage is not configured", reason=BUDGETS_UNCONFIGURED
        )
    return plane.admin.budgets


def may_read(scope: IdentityScope, domain_id: str, auth_now: datetime) -> bool:
    return permits(scope, Permission.DATA_READ, now=auth_now, domain_id=domain_id) is True


def _view(
    computed: BudgetStatus, scope: IdentityScope, auth_now: datetime, domain_id: str
) -> BudgetStatusView:
    cloud = str(scope.cloud)
    can_propose = (
        permits(scope, Permission.ACTION_PROPOSE, now=auth_now, domain_id=domain_id) is True
    )
    return BudgetStatusView(
        **computed.model_dump(),
        can_propose=can_propose,
        gateway_advisory_only=cloud == _ADVISORY_CLOUD,
        cloud=cloud,
    )


async def status_for(
    budget: SpendBudget,
    store: LedgerStore,
    scope: IdentityScope,
    now: datetime,
    auth_now: datetime,
) -> BudgetStatusView:
    """Evaluate one budget the caller may already read."""
    computed = await evaluate_budget(budget, StoreLedgerReader(store), scope.customer_id, now)
    return _view(computed, scope, auth_now, budget.domain_id.root)


async def load_budget(
    request: Request, state: AuthzState, scope: IdentityScope, budget_id: str
) -> SpendBudget:
    """The stored budget, or 404 ``budget_not_found`` (also when the caller may not read it)."""
    document = await budgets_admin(request).get(scope.customer_id, budget_id)
    body = None if document is None or document.status == "retired" else document.body
    if not isinstance(body, SpendBudget):
        raise NotFoundError("no such budget", reason=BUDGET_NOT_FOUND)
    if not may_read(scope, body.domain_id.root, now_of(state)):
        await record_denial(
            state, request, scope, Permission.DATA_READ, body.domain_id.root, "target_out_of_scope"
        )
        raise NotFoundError("no such budget", reason=BUDGET_NOT_FOUND)
    return body


async def read_status(
    request: Request,
    state: AuthzState,
    store: LedgerStore,
    scope: IdentityScope,
    budget_id: str,
    now: datetime,
) -> BudgetStatusView:
    budget = await load_budget(request, state, scope, budget_id)
    return await status_for(budget, store, scope, now, now_of(state))


async def list_statuses(
    request: Request,
    state: AuthzState,
    store: LedgerStore,
    scope: IdentityScope,
    now: datetime,
    *,
    limit: int,
    cursor: str | None,
) -> BudgetStatusPage:
    """At most ``limit`` readable budgets after ``cursor`` (a budget id), ordered by id."""
    auth_now = now_of(state)
    documents = await budgets_admin(request).list(scope.customer_id, limit=SCAN_LIMIT)
    readable: list[SpendBudget] = []
    for document in documents:
        body = document.body
        if not isinstance(body, SpendBudget):
            _LOG.warning(
                "stored budget skipped",
                extra={"event": "finops.budgets.skipped", "reason": "budget_invalid"},
            )
            continue
        if may_read(scope, body.domain_id.root, auth_now):
            readable.append(body)
    readable.sort(key=lambda b: b.budget_id.root)
    if cursor is not None:
        readable = [b for b in readable if b.budget_id.root > cursor]
    page = readable[:limit]
    items = [await status_for(b, store, scope, now, auth_now) for b in page]
    more = len(readable) > limit
    return BudgetStatusPage(
        items=tuple(items),
        next_cursor=page[-1].budget_id.root if more and page else None,
        truncated=len(documents) >= SCAN_LIMIT,
    )
