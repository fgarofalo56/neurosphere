"""Propose a cap change at the cut-off threshold (PRP-115 item 5).

``POST /api/v1/finops/budgets/{budget_id}/cutoff-proposal`` turns a crossed cut-off into a
``budget_cap_change`` intent DRAFTED through ``ActionApi.draft`` with the caller's own identity, so
validate, confirmation, maker-checker approval and the executor apply as for any action. Nothing
is applied here, nothing is applied without a second person's approval, and nothing is cut off
automatically: the worker only alerts.

* Authorization: ``action.propose`` on the budget's domain. A caller who may not read the budget
  gets 404 ``budget_not_found`` (denial recorded); one who may read it but not propose gets 403.
* Preconditions, checked here at draft against a fresh evaluation: the budget is evaluable and its
  cut-off threshold (the highest one) is crossed (409 ``cutoff_not_crossed`` otherwise). The result
  is attached as the server-made prerequisite ``budget_cutoff_crossed`` and as cost evidence.
  The target version is the live fragment ETag; the connector's dry run (validate) and its apply
  re-check it (``stale_version``), so a gateway that moved since is refused.
* ``budget_cap_change`` is NOT a governed-route kind: the generic draft route stays PRP-34's
  approval-gated cap change, so a cap cut here can later be raised or restored there. What this
  route adds is the server-made ``budget_cutoff_crossed`` prerequisite, which a generic draft
  cannot carry (``DraftIntentBody`` has no such field and forbids extras). The budget's state is
  NOT re-evaluated at execution (the executor and the connector are not part of this PRP); it is
  recorded as a follow-up (#574).
* The diff comes from the LIVE grant (a ``GrantCapReader``): the person chooses a grant of the
  budget's domain and a reduction percentage; every live limit is reduced by that percentage
  (integer arithmetic, never below 1) and the diff names the complete limit set the connector
  requires. A budget is money and a grant cap is tokens: no conversion is assumed or made.
* The reader is read from ``app.state.budget_cap_reader``. Its production binding (the APIM
  fragment read, which needs the G17 manage gate) is OPEN, so without it the route answers 409
  ``grant_cap_read_unavailable`` and logs it; it never invents a version or a limit.
* Government (or any deployment without a write connector) drafts an advisory intent only: the
  connector refuses to apply it there and the view says so.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Final, Literal, Protocol, runtime_checkable

from fastapi import Request
from neurosphere_connector.write import WriteRequest
from neurosphere_contracts.actions.v1.action_intent import (
    EvidenceRef,
    PatchOperation,
    PrerequisiteResult,
    ProposedDiff,
)
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.auth.scope import Permission, permits
from neurosphere_core.catalog import format_timestamp
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    ForbiddenError,
    InvalidSchemaError,
)
from neurosphere_core.finops.budget_eval import BudgetStatus, evaluate_budget
from neurosphere_core.ledger import LedgerStore
from neurosphere_core.ledger.service import StoreLedgerReader
from neurosphere_core.scope import IdentityScope
from pydantic import BaseModel, ConfigDict, Field

from neurosphere_api.actions.dependencies import ActionPlane
from neurosphere_api.actions.models import ActionView, DraftIntentBody
from neurosphere_api.actions.service import ActionApi
from neurosphere_api.audit.access import now_of, record_denial
from neurosphere_api.authz import AuthzState
from neurosphere_api.finops.budgets.service import load_budget

__all__ = [
    "BUDGET_CAP_KIND",
    "CUTOFF_NOT_CROSSED",
    "GRANT_CAP_READ_UNAVAILABLE",
    "STATE_ATTRIBUTE",
    "CutoffProposalBody",
    "GrantCapReader",
    "LiveGrantCap",
    "propose_cutoff_change",
]

BUDGET_CAP_KIND: Final = "budget_cap_change"
CUTOFF_NOT_CROSSED: Final = "cutoff_not_crossed"
GRANT_CAP_READ_UNAVAILABLE: Final = "grant_cap_read_unavailable"
STATE_ATTRIBUTE: Final = "budget_cap_reader"
CHECK_ID: Final = "budget_cutoff_crossed"
MAX_REDUCTION_PERCENT: Final = 95

_LOG: Final = logging.getLogger("neurosphere.api.finops.budgets")
_GRANT_ID: Final = (
    r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:grant:[A-Za-z0-9._/=-]{1,200}$"
)
_IDEMPOTENCY: Final = r"^[A-Za-z0-9._:-]{16,128}$"


class CutoffProposalBody(BaseModel):
    """What the person chooses. Identity, target version, limits and the diff are server-side."""

    model_config = ConfigDict(extra="forbid")

    grant_id: Annotated[str, Field(pattern=_GRANT_ID, max_length=512)]
    reduction_percent: Annotated[int, Field(ge=1, le=MAX_REDUCTION_PERCENT)]
    idempotency_key: Annotated[str, Field(pattern=_IDEMPOTENCY)]
    channel: Literal["button", "chat", "rest", "mcp"] = "rest"


@dataclass(frozen=True)
class LiveGrantCap:
    """A grant's live gateway cap, read at proposal time (``target_version`` is its ETag)."""

    target_version: str
    target_kind: str
    counter_key: str
    metric_namespace: str
    tokens_per_minute: int | None = None
    token_quota: int | None = None
    quota_period: str | None = None


@runtime_checkable
class GrantCapReader(Protocol):
    async def read(
        self, scope: IdentityScope, domain_id: str, grant_id: str
    ) -> LiveGrantCap | None:
        """The live cap of ``grant_id``, or ``None`` when it is not a published grant of
        ``domain_id``. Raises on a read failure; never guesses."""
        ...


def _reduced(value: int, percent: int) -> int:
    return max(1, value * (100 - percent) // 100)


def _operations(live: LiveGrantCap, percent: int) -> list[PatchOperation]:
    ops = [
        PatchOperation(op="test", path="/target/kind", value=live.target_kind),
        PatchOperation(op="test", path="/counter_key", value=live.counter_key),
        PatchOperation(op="test", path="/metric_namespace", value=live.metric_namespace),
    ]
    changed = False
    if live.tokens_per_minute is not None:
        new = _reduced(live.tokens_per_minute, percent)
        changed = changed or new != live.tokens_per_minute
        ops.append(PatchOperation(op="replace", path="/limits/tokens_per_minute", value=new))
    if live.token_quota is not None:
        new = _reduced(live.token_quota, percent)
        changed = changed or new != live.token_quota
        ops.append(PatchOperation(op="replace", path="/limits/token_quota", value=new))
        if live.quota_period is not None:
            ops.append(
                PatchOperation(op="replace", path="/limits/quota_period", value=live.quota_period)
            )
    if not changed:
        raise InvalidSchemaError("the reduction changes no limit", reason="cap_unchanged")
    return ops


def _reader(request: Request) -> GrantCapReader:
    reader = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(reader, GrantCapReader):
        _LOG.warning(
            "cap proposal refused",
            extra={
                "event": "finops.budgets.cap_reader_unbound",
                "reason": GRANT_CAP_READ_UNAVAILABLE,
            },
        )
        raise CapabilityUnavailableError(
            GRANT_CAP_READ_UNAVAILABLE, "the live grant cap cannot be read in this deployment"
        )
    return reader


def _precondition(status: BudgetStatus, at: datetime) -> PrerequisiteResult:
    return PrerequisiteResult.model_validate(
        {
            "check_id": CHECK_ID,
            "status": "passed",
            "detail": (
                f"budget {status.budget_id} at {status.percent}% reached cut-off "
                f"{status.cutoff_threshold}% ({status.period} period)"
            ),
            "evaluated_at": format_timestamp(at),
            "evidence_ids": [],
        }
    )


def _evidence(status: BudgetStatus, cloud: str, customer: str, at: datetime) -> EvidenceRef:
    start = status.period_start.strftime("%Y%m%d")
    return EvidenceRef.model_validate(
        {
            "evidence_id": f"budget-{status.budget_id}-{start}",
            "kind": "cost_record",
            "ref": f"{cloud}:{customer}:finops:budget:{status.budget_id}",
            "observed_at": format_timestamp(at),
        }
    )


async def propose_cutoff_change(
    request: Request,
    state: AuthzState,
    plane: ActionPlane,
    store: LedgerStore,
    scope: IdentityScope,
    budget_id: str,
    body: CutoffProposalBody,
    now: datetime,
    correlation_id: str,
) -> tuple[ActionView, bool]:
    budget = await load_budget(request, state, scope, budget_id)
    domain = budget.domain_id.root
    if permits(scope, Permission.ACTION_PROPOSE, now=now_of(state), domain_id=domain) is not True:
        await record_denial(
            state, request, scope, Permission.ACTION_PROPOSE, domain, "target_out_of_scope"
        )
        raise ForbiddenError("insufficient scope for this operation", reason="target_out_of_scope")
    # Fresh evaluation at draft: the precondition is the cut-off, not what a page showed earlier.
    status = await evaluate_budget(budget, StoreLedgerReader(store), scope.customer_id, now)
    if status.state != "ok" or not status.cutoff_crossed:
        raise CapabilityUnavailableError(
            CUTOFF_NOT_CROSSED, "the budget has not reached its cut-off threshold"
        )
    live = await _reader(request).read(scope, domain, body.grant_id)
    if live is None:
        raise InvalidSchemaError(
            "the grant is not a published grant of the budget's domain",
            reason="grant_not_in_domain",
        )
    operations = _operations(live, body.reduction_percent)
    target = TargetRef(canonical_id=body.grant_id, entity_type="grant")
    diff = ProposedDiff(format="json_patch", operations=operations)
    connector = plane.connector_for(BUDGET_CAP_KIND, domain)
    if connector is not None:
        planned = await connector.dry_run(
            WriteRequest(target=target, target_version=live.target_version, proposed_diff=diff)
        )
        diff = planned.planned_diff
    draft = DraftIntentBody(
        action_kind=BUDGET_CAP_KIND,
        target=target,
        target_version=live.target_version,
        proposed_diff=diff,
        evidence=[_evidence(status, str(scope.cloud), scope.customer_id, now)],
        idempotency_key=body.idempotency_key,
        channel=body.channel,
    )
    return await ActionApi(plane).draft(
        scope,
        domain,
        draft,
        correlation_id,
        prerequisite_results=[_precondition(status, now)],
        governed_route=True,
    )
