"""The two governance draft tools (PRP-116 item 3). Drafts only: nothing confirms, approves or
executes from chat or MCP.

* ``request_policy_exception(violation_id, reason_code, expiry_days)`` resolves the violation in
  the caller's scope, rechecks ``action.propose`` in the VIOLATION'S domain at execution time and
  calls PRP-105's exception-request service, which opens a HITL ``policy_exception`` review
  (state ``requested``). It returns the exception and review item ids and "decide in the review
  queue". The justification text is a fixed server sentence naming the channel: a model never
  writes text into the exception or its audit record.
* ``draft_enforcement_mode_change(binding_id, mode)`` resolves the binding's domain from the
  binding store (never an argument), rechecks ``action.propose`` there, refuses ``enforce`` on a
  point that cannot block (``point_cannot_enforce``, PRP-105's capability table) and drafts an
  ``enforcement_mode_change`` intent with PRP-105's diff grammar through the action service
  (channel ``chat`` or ``mcp``). It returns the intent id and "confirm in the UI".

An id outside the caller's scope (other customer or cloud, a domain without a role, unknown) is
refused ``target_out_of_scope``, exactly like a missing one. The idempotency key of a mode-change
draft is derived from the change itself, as ``propose_action`` does.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final

from neurosphere_contracts.actions.v1.target_ref import TargetRef as ActionTargetRef

from neurosphere_core.actions import DraftRequest
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.auth.scope import Permission, domains_with_permission, permits
from neurosphere_core.copilot.tools.errors import ToolPermissionError
from neurosphere_core.copilot.tools.governance_models import (
    DraftEnforcementModeChangeArgs,
    ExceptionRequestRow,
    ModeChangeDraftRow,
    RequestPolicyExceptionArgs,
)
from neurosphere_core.copilot.tools.governance_ports import (
    BindingReader,
    ExceptionRequester,
    GovernanceToolContext,
    Row,
    ViolationReader,
    build_result,
    in_scope,
    locate_violation,
    text_of,
)
from neurosphere_core.copilot.tools.models import ToolResult
from neurosphere_core.copilot.tools.ports import ActionDrafter
from neurosphere_core.errors import ForbiddenError
from neurosphere_core.governance.policy import (
    ENFORCEMENT_MODE_CHANGE_KIND,
    ENFORCEMENT_POINT_CAPABILITIES,
    ExceptionRequest,
    mode_change_diff,
    mode_change_target,
    mode_change_target_version,
)
from neurosphere_core.scope import IdentityScope

__all__ = [
    "JUSTIFICATION_BY_CHANNEL",
    "POINT_CANNOT_ENFORCE",
    "TARGET_OUT_OF_SCOPE",
    "draft_specs",
]

TARGET_OUT_OF_SCOPE: Final = "target_out_of_scope"
POINT_CANNOT_ENFORCE: Final = "point_cannot_enforce"

#: The fixed justification text of an exception requested from chat or MCP (no model text).
JUSTIFICATION_BY_CHANNEL: Final = {
    "chat": "Requested through the NeuroSphere copilot; the reason is the reason code.",
    "mcp": "Requested through the NeuroSphere MCP server; the reason is the reason code.",
}
_DEFAULT_JUSTIFICATION: Final = (
    "Requested through a NeuroSphere tool; the reason is the reason code."
)


def _out_of_scope() -> ForbiddenError:
    return ForbiddenError("target is outside the caller's scope", reason=TARGET_OUT_OF_SCOPE)


def _member_domains(scope: IdentityScope, now: Any) -> list[str]:
    """Every domain the caller holds any unexpired role in (where a violation may be found)."""
    domains: set[str] = set()
    for permission in Permission:
        domains |= domains_with_permission(scope, permission, now=now)
    return sorted(domains)


def _request_policy_exception(
    ctx: GovernanceToolContext, violations: ViolationReader, requester: ExceptionRequester
) -> Any:
    async def run(scope: IdentityScope, args: RequestPolicyExceptionArgs) -> ToolResult:
        now = ctx.clock()
        if not domains_with_permission(scope, Permission.ACTION_PROPOSE, now=now):
            raise ToolPermissionError(Permission.ACTION_PROPOSE.value)
        stored = await locate_violation(
            violations, scope, _member_domains(scope, now), args.violation_id
        )
        if stored is None:
            raise _out_of_scope()
        domain = text_of(stored.violation.domain_id) or ""
        # Execution-time recheck on the violation's OWN domain (the service checks it again).
        if not permits(scope, Permission.ACTION_PROPOSE, now=now, domain_id=domain):
            raise ToolPermissionError(Permission.ACTION_PROPOSE.value)
        result = await requester.request(
            scope,
            ExceptionRequest(
                domain_id=domain,
                violation_id=args.violation_id,
                justification_code=args.reason_code,
                justification_text=JUSTIFICATION_BY_CHANNEL.get(
                    ctx.channel, _DEFAULT_JUSTIFICATION
                ),
                expires_at=now + timedelta(days=args.expiry_days),
            ),
            correlation_id=ctx.correlation_id,
            channel=ctx.channel,
        )
        exception = result.exception.exception
        row = ExceptionRequestRow(
            exception_id=text_of(exception.exception_id) or "",
            violation_id=args.violation_id,
            domain_id=domain,
            review_item_id=str(result.review_item.item_id),
            status="requested",
            expires_at=text_of(exception.expires_at) or "",
        )
        record: Row = (
            row.exception_id,
            "policy_exception",
            "governance_policy",
            text_of(exception.requested_at),
            row.model_dump(mode="json"),
        )
        return build_result(ctx, "request_policy_exception", [record], [domain], truncated=False)

    return run


def _draft_enforcement_mode_change(
    ctx: GovernanceToolContext, bindings: BindingReader, drafter: ActionDrafter
) -> Any:
    async def run(scope: IdentityScope, args: DraftEnforcementModeChangeArgs) -> ToolResult:
        now = ctx.clock()
        if not domains_with_permission(scope, Permission.ACTION_PROPOSE, now=now):
            raise ToolPermissionError(Permission.ACTION_PROPOSE.value)
        stored = await bindings.get(scope.customer_id, args.binding_id)
        if stored is None or stored.retired:
            raise _out_of_scope()
        binding = stored.binding
        if not in_scope(scope, binding.cloud, binding.customer_id, binding.domain_id):
            raise _out_of_scope()
        if text_of(binding.binding_id) != args.binding_id:
            raise _out_of_scope()
        domain = text_of(binding.domain_id) or ""
        # The domain is a server fact about the binding; the permission is rechecked there now.
        if not permits(scope, Permission.ACTION_PROPOSE, now=now, domain_id=domain):
            raise ToolPermissionError(Permission.ACTION_PROPOSE.value)
        point = text_of(binding.point) or ""
        capability = ENFORCEMENT_POINT_CAPABILITIES.get(point)  # pyright: ignore[reportArgumentType, reportCallIssue]
        if args.mode == "enforce" and (capability is None or not capability.can_block):
            raise ForbiddenError(
                "this enforcement point cannot block, so it cannot be set to enforce",
                reason=POINT_CANNOT_ENFORCE,
            )
        diff = mode_change_diff(binding, args.mode)  # refuses an unchanged mode
        target = ActionTargetRef.model_validate(mode_change_target(binding).model_dump(mode="json"))
        target_version = mode_change_target_version(stored.version)
        digest = sha256_digest(
            {
                "channel": ctx.channel,
                "action_kind": ENFORCEMENT_MODE_CHANGE_KIND,
                "target": target.model_dump(mode="json"),
                "target_version": target_version,
                "proposed_diff": diff.model_dump(mode="json"),
            }
        )
        request = DraftRequest(
            action_kind=ENFORCEMENT_MODE_CHANGE_KIND,
            target=target,
            target_version=target_version,
            proposed_diff=diff,
            evidence=[],
            idempotency_key=f"{ctx.channel}-" + digest.removeprefix("sha256:")[:32],
            channel=ctx.channel,
        )
        intent = await drafter.draft(scope, request, domain_id=domain)
        current = text_of(binding.mode) or "audit"
        row = ModeChangeDraftRow(
            intent_id=text_of(intent.intent_id) or "",
            domain_id=domain,
            state=text_of(intent.state) or "",
            action_kind=intent.action_kind,
            binding_id=args.binding_id,
            point=point,
            current_mode=current,
            proposed_mode=args.mode,
            target_version=target_version,
        )
        record: Row = (
            row.intent_id,
            "action_intent",
            "action_service",
            text_of(intent.created_at),
            row.model_dump(mode="json"),
        )
        return build_result(
            ctx, "draft_enforcement_mode_change", [record], [domain], truncated=False
        )

    return run


def draft_specs(ctx: GovernanceToolContext) -> list[tuple[str, Any, Any]]:
    """``(name, args model, handler)`` of each draft tool whose ports are bound."""
    ports = ctx.ports
    out: list[tuple[str, Any, Any]] = []
    if ports.violations is not None and ports.exceptions is not None:
        out.append(
            (
                "request_policy_exception",
                RequestPolicyExceptionArgs,
                _request_policy_exception(ctx, ports.violations, ports.exceptions),
            )
        )
    if ports.bindings is not None and ctx.drafter is not None:
        out.append(
            (
                "draft_enforcement_mode_change",
                DraftEnforcementModeChangeArgs,
                _draft_enforcement_mode_change(ctx, ports.bindings, ctx.drafter),
            )
        )
    return out
