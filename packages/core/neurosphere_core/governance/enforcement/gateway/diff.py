"""Diff grammar of ``gateway_policy_apply`` (PRP-112 item 2).

One ``replace /gateway_enforcement`` whose value is the :class:`GatewayEnforcementPlan` as JSON.
The APIM connector's ``dry_run`` adds the plan digest as a leading ``test /plan_digest``
operation (PRP-34), so the approver's confirmation binds the exact gateway plan.
:func:`parse_apply_diff` is the strict inverse: anything else is ``invalid_schema`` reason
``bad_gateway_enforcement_diff``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from pydantic import ValidationError

from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.governance.enforcement.gateway.plan import GatewayEnforcementPlan

__all__ = [
    "BAD_GATEWAY_ENFORCEMENT_DIFF",
    "GATEWAY_ENFORCEMENT_PATH",
    "GATEWAY_POLICY_APPLY_KIND",
    "PLAN_DIGEST_PATH",
    "VERSION_GOV_ABSENT",
    "VERSION_GOV_PRESENT",
    "apply_diff",
    "parse_apply_diff",
    "parse_apply_operations",
]

GATEWAY_POLICY_APPLY_KIND: Final = "gateway_policy_apply"
GATEWAY_ENFORCEMENT_PATH: Final = "/gateway_enforcement"
PLAN_DIGEST_PATH: Final = "/plan_digest"
BAD_GATEWAY_ENFORCEMENT_DIFF: Final = "bad_gateway_enforcement_diff"
# The intent's ``target_version``: whether the binding's governance fragment is on the gateway.
# Staleness beyond that is caught by the plan digest and the connector's If-Match writes.
VERSION_GOV_ABSENT: Final = "gov-fragment-absent"
VERSION_GOV_PRESENT: Final = "gov-fragment-present"


def _bad(detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, reason=BAD_GATEWAY_ENFORCEMENT_DIFF)


def apply_diff(plan: GatewayEnforcementPlan) -> ProposedDiff:
    """The diff a maker drafts (the connector binds the plan digest in at dry run)."""
    return ProposedDiff(
        format="json_patch",
        operations=[
            PatchOperation(
                op="replace", path=GATEWAY_ENFORCEMENT_PATH, value=plan.model_dump(mode="json")
            )
        ],
    )


def parse_apply_operations(operations: Sequence[Any]) -> GatewayEnforcementPlan:
    """The plan of a list of patch operations (``op``/``path``/``value`` attributes)."""
    digests = [op for op in operations if op.path == PLAN_DIGEST_PATH]
    rest = [op for op in operations if op.path != PLAN_DIGEST_PATH]
    if len(digests) > 1 or any(op.op != "test" for op in digests):
        raise _bad("the plan digest must be one test operation")
    if len(rest) != 1:
        raise _bad("a gateway enforcement diff replaces /gateway_enforcement exactly once")
    op = rest[0]
    if (
        op.op != "replace"
        or op.path != GATEWAY_ENFORCEMENT_PATH
        or not isinstance(op.value, Mapping)
    ):
        raise _bad("a gateway enforcement diff replaces /gateway_enforcement with a plan")
    try:
        return GatewayEnforcementPlan.model_validate(op.value)
    except ValidationError as exc:
        raise _bad("invalid gateway enforcement plan") from exc


def parse_apply_diff(diff: ProposedDiff) -> GatewayEnforcementPlan:
    """Strict inverse of :func:`apply_diff` (a leading ``test /plan_digest`` is allowed)."""
    if diff.format != "json_patch":
        raise _bad("unsupported diff format")
    return parse_apply_operations(diff.operations)
