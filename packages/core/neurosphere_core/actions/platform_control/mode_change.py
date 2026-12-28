"""``enforcement_mode_change``: move one enforcement binding between off, audit and enforce.

Target ``<cloud>:<customer>:neurosphere:enforcement_binding:<binding_id>``, target version
``v<admin_config version>`` and the diff of
:func:`~neurosphere_core.governance.policy.mode_change_diff` (``test /mode`` current,
``replace /mode`` new), the only grammar that can carry ``enforce`` (GD-7).

``enforce`` on a point that cannot block in THIS deployment's cloud is refused in the dry run
with ``point_cannot_enforce`` and nothing is written. The source is
:data:`~neurosphere_core.governance.policy.ENFORCEMENT_POINT_CAPABILITIES` (``can_block``) plus
the cloud limit its ``gateway`` row states ("Commercial only", :data:`COMMERCIAL_ONLY_POINTS`).

Apply is :meth:`BindingStore.set_mode` with the executed intent and approving audit ids
(``last_intent_id`` / ``last_audit_id``; the store resets ``state`` to ``pending``), then a store
read and :meth:`BindingStore.set_state` stamping ``last_verified_at`` with the state left as it
is: the binding's mode in NeuroSphere is verified, while whether a point applied it stays the
point's own ``state`` to report. Rollback puts the prior mode back unless a later change moved
the binding (``not_needed``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, cast

from neurosphere_contracts.actions.v1.target_ref import TargetRef

from neurosphere_core.actions.errors import ActionValidationError
from neurosphere_core.actions.platform_control._common import (
    Clock,
    check,
    check_cloud,
    decode_token,
    encode_token,
    evidence,
    neurosphere_target_id,
    not_found,
    principal_id,
    require_evidence,
    require_intent_domain,
    require_kind,
    stale,
    token_field,
    utc_now,
)
from neurosphere_core.actions.platform_control.protocol import (
    ACTION_KIND_MISMATCH,
    POINT_CANNOT_ENFORCE,
    ROLLBACK_TOKEN_INVALID,
    AppliedChange,
    PlannedChange,
    PlatformControlContext,
    PlatformControlRequest,
    ReadBack,
    ReadBackCheck,
    RollbackOutcome,
)
from neurosphere_core.errors import CapabilityUnavailableError, InvalidSchemaError
from neurosphere_core.governance.policy.actions import (
    ENFORCEMENT_BINDING_ENTITY_TYPE,
    ENFORCEMENT_MODE_CHANGE_KIND,
    ModeChangeDiff,
    parse_mode_change_diff,
)
from neurosphere_core.governance.policy.capabilities import (
    ENFORCEMENT_POINT_CAPABILITIES,
    PointCapability,
)
from neurosphere_core.governance.policy.models import EnforcementModeName
from neurosphere_core.governance.policy.store import BindingStore, StoredBinding

__all__ = ["COMMERCIAL_ONLY_POINTS", "EnforcementModeChangeHandler", "point_can_enforce"]

#: Points whose capability row limits blocking to Commercial (``gateway``: "Commercial only").
COMMERCIAL_ONLY_POINTS: Final = frozenset({"gateway"})
_KINDS: Final = frozenset({ENFORCEMENT_MODE_CHANGE_KIND})
_TYPES: Final = frozenset({ENFORCEMENT_BINDING_ENTITY_TYPE})
_MODES: Final[dict[str, EnforcementModeName]] = {
    "off": "off",
    "audit": "audit",
    "enforce": "enforce",
}


def point_can_enforce(point: str, cloud: str) -> bool:
    """True only when ``point`` can block in ``cloud`` (unknown points cannot)."""
    capability = cast(Mapping[str, PointCapability], ENFORCEMENT_POINT_CAPABILITIES).get(point)
    if capability is None or not capability.can_block:
        return False
    return not (point in COMMERCIAL_ONLY_POINTS and cloud != "commercial")


def _mode_of(stored: StoredBinding) -> str:
    return stored.binding.mode.root if stored.binding.mode is not None else "audit"


class EnforcementModeChangeHandler:
    """Changes a binding's mode through :meth:`BindingStore.set_mode`."""

    def __init__(
        self, *, bindings: BindingStore, deployment_cloud: str, clock: Clock = utc_now
    ) -> None:
        self._bindings = bindings
        self._cloud = check_cloud(deployment_cloud)
        self._clock = clock

    @property
    def entity_types(self) -> frozenset[str]:
        return _TYPES

    @property
    def action_kinds(self) -> frozenset[str]:
        return _KINDS

    # -- helpers ---------------------------------------------------------------------------

    def _binding_id(self, ctx: PlatformControlContext, target: TargetRef) -> str:
        return neurosphere_target_id(
            target, ENFORCEMENT_BINDING_ENTITY_TYPE, self._cloud, ctx.scope
        )

    async def _load(self, ctx: PlatformControlContext, binding_id: str) -> StoredBinding:
        scope = ctx.scope
        stored = await self._bindings.get(scope.customer_id, binding_id)
        if (
            stored is None
            or stored.retired
            or stored.binding.cloud.root != self._cloud
            or stored.binding.domain_id.root not in scope.allowed_domains
        ):
            raise not_found()
        return stored

    async def _resolve(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> tuple[str, ModeChangeDiff, StoredBinding]:
        require_kind(request, _KINDS, _TYPES)
        binding_id = self._binding_id(ctx, request.target)
        try:
            diff = parse_mode_change_diff(request.proposed_diff)
        except InvalidSchemaError as exc:
            raise ActionValidationError(
                ACTION_KIND_MISMATCH,
                "the diff is not an enforcement_mode_change diff",
                errors=exc.errors,
            ) from None
        return binding_id, diff, await self._load(ctx, binding_id)

    def _check(
        self, request: PlatformControlRequest, diff: ModeChangeDiff, stored: StoredBinding
    ) -> None:
        if request.target_version != f"v{stored.version}":
            raise stale("the binding changed since the intent was confirmed")
        if _mode_of(stored) != diff.current_mode:
            raise stale("the binding is no longer in the mode the intent was confirmed against")
        point = stored.binding.point.root
        if diff.mode == "enforce" and not point_can_enforce(point, self._cloud):
            raise CapabilityUnavailableError(
                POINT_CANNOT_ENFORCE, "this enforcement point cannot block in this deployment"
            )

    def _evidence(
        self, request: PlatformControlRequest, diff: ModeChangeDiff, stored: StoredBinding
    ) -> dict[str, Any]:
        binding = stored.binding
        return evidence(
            request,
            binding_id=binding.binding_id.root,
            policy_id=binding.policy_id.root,
            point=binding.point.root,
            domain_id=binding.domain_id.root,
            mode_before=diff.current_mode,
            mode_after=diff.mode,
        )

    # -- handler calls ---------------------------------------------------------------------

    async def current_version(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> str | None:
        require_kind(request, _KINDS, _TYPES)
        stored = await self._load(ctx, self._binding_id(ctx, request.target))
        return stored.etag

    async def plan(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> PlannedChange:
        _, diff, stored = await self._resolve(ctx, request)
        self._check(request, diff, stored)
        return PlannedChange(
            target=request.target,
            target_version=request.target_version,
            planned_diff=request.proposed_diff,
            would_change=True,
            evidence=self._evidence(request, diff, stored),
        )

    async def apply(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> AppliedChange:
        binding_id, diff, stored = await self._resolve(ctx, request)
        self._check(request, diff, stored)
        intent_id, audit_id = require_evidence(ctx)
        scope = ctx.scope
        updated_by = principal_id(scope)
        changed = await self._bindings.set_mode(
            scope.customer_id,
            binding_id,
            diff.mode,
            if_match=stored.etag,
            updated_by=updated_by,
            intent_id=intent_id,
            audit_id=audit_id,
        )
        final = changed
        read = await self._bindings.get(scope.customer_id, binding_id)
        if read is not None and _mode_of(read) == diff.mode:
            final = await self._bindings.set_state(
                scope.customer_id,
                binding_id,
                read.binding.state,
                intent_id=intent_id,
                audit_id=audit_id,
                if_match=read.etag,
                updated_by=updated_by,
                verified_at=self._clock(),
            )
        token = encode_token(
            ENFORCEMENT_MODE_CHANGE_KIND,
            {
                "target_id": request.target.canonical_id,
                "binding_id": binding_id,
                "prior_mode": diff.current_mode,
                "version_after": final.version,
            },
        )
        stamped = self._evidence(request, diff, stored)
        stamped.update(
            last_intent_id=intent_id,
            last_audit_id=audit_id,
            last_verified_at=(
                final.binding.last_verified_at.root if final.binding.last_verified_at else None
            ),
        )
        return AppliedChange(
            target=request.target,
            version_before=request.target_version,
            version_after=f"v{final.version}",
            applied_diff=request.proposed_diff,
            rollback_token=token,
            evidence=stamped,
        )

    async def read_back(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> ReadBack:
        _, diff, stored = await self._resolve(ctx, request)
        binding = stored.binding
        last_intent = binding.last_intent_id.root if binding.last_intent_id else None
        observed: dict[str, Any] = {
            "mode": _mode_of(stored),
            "state": binding.state,
            "last_intent_id": last_intent,
            "last_audit_id": binding.last_audit_id.root if binding.last_audit_id else None,
            "last_verified_at": (
                binding.last_verified_at.root if binding.last_verified_at else None
            ),
        }
        # ``test /mode`` is the precondition the dry run checked; after the change only the
        # replaced value is observable.
        checks: list[ReadBackCheck] = [check("replace", "/mode", diff.mode, observed["mode"])]
        if ctx.intent_id is not None:
            checks.append(check("test", "/last_intent_id", ctx.intent_id, last_intent))
        return ReadBack(
            target=request.target,
            observed_state=observed,
            observed_version=f"v{stored.version}",
            checks=tuple(checks),
        )

    async def rollback(
        self, ctx: PlatformControlContext, target: TargetRef, rollback_token: str
    ) -> RollbackOutcome:
        body = decode_token(rollback_token, _KINDS)
        binding_id = self._binding_id(ctx, target)
        if (
            token_field(body, "target_id", str) != target.canonical_id
            or token_field(body, "binding_id", str) != binding_id
        ):
            raise InvalidSchemaError(
                "the token names another target", reason=ROLLBACK_TOKEN_INVALID
            )
        prior = _MODES.get(token_field(body, "prior_mode", str))
        if prior is None:
            raise InvalidSchemaError(
                "the token names an unknown mode", reason=ROLLBACK_TOKEN_INVALID
            )
        version_after = token_field(body, "version_after", int)
        stored = await self._load(ctx, binding_id)
        require_intent_domain(ctx, stored.binding.domain_id.root)
        if stored.version != version_after or _mode_of(stored) == prior:
            # Already rolled back, or a later change moved the binding: undoing it would be wrong.
            return RollbackOutcome(target=target, status="not_needed")
        scope = ctx.scope
        restored = await self._bindings.set_mode(
            scope.customer_id,
            binding_id,
            prior,
            if_match=stored.etag,
            updated_by=principal_id(scope),
            intent_id=ctx.intent_id,
            audit_id=ctx.audit_id,
        )
        return RollbackOutcome(
            target=target, status="rolled_back", version_after=f"v{restored.version}"
        )
