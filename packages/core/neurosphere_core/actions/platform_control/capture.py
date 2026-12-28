"""``capture_policy_change``: propose, activate, suspend or retire a capture policy.

PRP-108 defines the action diff grammar here and maps it onto PRP-103's
:class:`~neurosphere_core.interactions.policy_store.CapturePolicyChange`. Target
``<cloud>:<customer>:neurosphere:capture_policy:<capture_policy_id>``, target version
``v<stored version>`` (``v0`` when proposing a policy that does not exist yet)::

    [{"op": "test",    "path": "/version", "value": <stored version, 0 = none>},
     {"op": "replace", "path": "/state",   "value": <proposed | active | suspended | retired>},
     {"op": "replace", "path": "/policy",  "value": {<full CapturePolicy body>}}]   # propose only

``/state`` names the stage (``proposed`` = propose, ``active`` = activate, ``suspended`` =
suspend, ``retired`` = retire). ``/policy`` is required for ``propose`` and forbidden otherwise;
its server-set fields (``version``, ``previous_version``, ``state``, the approval ids,
``effective_from``) are ignored, exactly as PRP-103 documents: a client may send back the body it
read, and the stored record always names the version it really replaced. Each operation appears
once; anything else is ``action_kind_mismatch``.

Apply goes ONLY through :func:`~neurosphere_core.interactions.policy_store.
apply_capture_policy_change` with the approving audit id, so an activation carries the executed
intent's ``approved_intent_id`` / ``approved_audit_id`` and a missing approval is refused there.
Read-back uses :func:`~neurosphere_core.interactions.policy_store.read_back_capture_policy`.
Evidence holds ids, versions, the stage and the domain; never a policy body, content or a
detector match (a proposed body is compared by digest).

Apply records the prior record in a
:class:`~neurosphere_core.actions.platform_control.snapshots.PriorStateStore` BEFORE the write;
the rollback token holds only the target, the snapshot key and the version written (bounded, so
it always fits the executor's 1024-character token). Rollback loads that snapshot (a missing one
is ``rollback_unavailable`` and writes nothing) and writes the prior record back through the shipped
:class:`~neurosphere_core.interactions.policy_store.CapturePolicyStore` (ETag-conditional, as a
new version); a policy the change created is retired, since the store has no delete.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from pydantic import ValidationError

from neurosphere_core.actions.errors import ActionValidationError
from neurosphere_core.actions.hashing import validate_proposed_diff
from neurosphere_core.actions.platform_control._common import (
    Clock,
    check,
    check_cloud,
    decode_token,
    encode_token,
    evidence,
    load_prior_state,
    neurosphere_target_id,
    not_found,
    record_prior_state,
    require_cloud,
    require_evidence,
    require_intent_domain,
    require_kind,
    stale,
    token_field,
    utc_now,
)
from neurosphere_core.actions.platform_control.protocol import (
    ACTION_KIND_MISMATCH,
    ROLLBACK_TOKEN_INVALID,
    AppliedChange,
    PlannedChange,
    PlatformControlContext,
    PlatformControlRequest,
    ReadBack,
    ReadBackCheck,
    RollbackOutcome,
)
from neurosphere_core.actions.platform_control.snapshots import PriorStateStore
from neurosphere_core.audit.builders import AuditContext
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.audit.repository import AuditRepository
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from neurosphere_core.interactions.policy import (
    CAPTURE_POLICY_ENTITY_TYPE,
    CAPTURE_POLICY_SCHEMA_VERSION,
    CapturePolicy,
    capture_policy_canonical_id,
    parse_capture_policy,
)
from neurosphere_core.interactions.policy_store import (
    OPERATION_APPLY,
    CapturePolicyChange,
    CapturePolicyStage,
    CapturePolicyStore,
    StoredCapturePolicy,
    apply_capture_policy_change,
    read_back_capture_policy,
)

__all__ = [
    "BAD_CAPTURE_CHANGE_DIFF",
    "CAPTURE_POLICY_CHANGE_KIND",
    "CAPTURE_STAGE_ALLOWED_FROM",
    "CapturePolicyChangeDiff",
    "CapturePolicyChangeHandler",
    "capture_change_diff",
    "capture_change_target",
    "capture_change_target_version",
    "parse_capture_change_diff",
]

CAPTURE_POLICY_CHANGE_KIND: Final = "capture_policy_change"
BAD_CAPTURE_CHANGE_DIFF: Final = "bad_capture_change_diff"

_VERSION_PATH: Final = "/version"
_STATE_PATH: Final = "/state"
_POLICY_PATH: Final = "/policy"
_STATE_BY_STAGE: Final[Mapping[str, str]] = {
    "propose": "proposed",
    "activate": "active",
    "suspend": "suspended",
    "retire": "retired",
}
_STAGE_BY_STATE: Final[Mapping[str, CapturePolicyStage]] = {
    "proposed": "propose",
    "active": "activate",
    "suspended": "suspend",
    "retired": "retire",
}
#: Stage -> stored states it may start from (``None`` = no stored policy). Mirrors PRP-103's
#: transition table so the dry run refuses what apply would refuse (a test pins the two).
CAPTURE_STAGE_ALLOWED_FROM: Final[Mapping[str, frozenset[str | None]]] = {
    "propose": frozenset({None, "proposed", "active", "suspended"}),
    "activate": frozenset({"proposed", "suspended"}),
    "suspend": frozenset({"active"}),
    "retire": frozenset({"proposed", "active", "suspended"}),
}
#: Fields a proposed body may carry but the server always sets (PRP-103).
_SERVER_FIELDS: Final = frozenset(
    {
        "schema_version",
        "version",
        "previous_version",
        "approved_intent_id",
        "approved_audit_id",
        "effective_from",
        "state",
    }
)
_KINDS: Final = frozenset({CAPTURE_POLICY_CHANGE_KIND})
_TYPES: Final = frozenset({CAPTURE_POLICY_ENTITY_TYPE})


@dataclass(frozen=True, slots=True)
class CapturePolicyChangeDiff:
    """A parsed ``capture_policy_change`` diff (``base_version`` 0 = no stored policy)."""

    stage: CapturePolicyStage
    base_version: int
    policy: Mapping[str, Any] | None


def _bad(detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(
        detail,
        errors=[ValidationIssue("/proposed_diff", detail)],
        reason=BAD_CAPTURE_CHANGE_DIFF,
    )


def capture_change_target(cloud: str, customer_id: str, policy_id: str) -> TargetRef:
    """The ``capture_policy`` target of a change intent."""
    return TargetRef(
        canonical_id=capture_policy_canonical_id(cloud, customer_id, policy_id),
        entity_type=CAPTURE_POLICY_ENTITY_TYPE,
    )


def capture_change_target_version(base_version: int) -> str:
    """``v<stored version>``; ``v0`` for a policy that does not exist yet."""
    if isinstance(base_version, bool) or base_version < 0:
        raise _bad("base_version must be 0 or a stored version")
    return f"v{base_version}"


def capture_change_diff(
    stage: CapturePolicyStage, base_version: int, policy: Mapping[str, Any] | None = None
) -> ProposedDiff:
    """The diff a steward confirms (``policy`` only for ``propose``)."""
    if stage not in _STATE_BY_STAGE:
        raise _bad("stage must be propose, activate, suspend or retire")
    capture_change_target_version(base_version)
    if (stage == "propose") != (policy is not None):
        raise _bad("propose needs the policy body and the other stages forbid it")
    if stage != "propose" and base_version < 1:
        raise _bad("only propose may start from no stored policy")
    operations: list[dict[str, Any]] = [
        {"op": "test", "path": _VERSION_PATH, "value": base_version},
        {"op": "replace", "path": _STATE_PATH, "value": _STATE_BY_STAGE[stage]},
    ]
    if policy is not None:
        operations.append({"op": "replace", "path": _POLICY_PATH, "value": dict(policy)})
    diff = ProposedDiff(
        format="json_patch",
        operations=[PatchOperation.model_validate(op) for op in operations],
    )
    validate_proposed_diff(diff)
    return diff


def parse_capture_change_diff(diff: ProposedDiff | Mapping[str, Any]) -> CapturePolicyChangeDiff:
    """Strict inverse of :func:`capture_change_diff` (operations in any order, each once)."""
    if isinstance(diff, ProposedDiff):
        parsed = diff
    else:
        try:
            parsed = ProposedDiff.model_validate(dict(diff))
        except (ValidationError, TypeError, ValueError):
            raise _bad("proposed_diff is not an RFC 6902 JSON Patch") from None
    validate_proposed_diff(parsed)
    allowed = {("test", _VERSION_PATH), ("replace", _STATE_PATH), ("replace", _POLICY_PATH)}
    found: dict[tuple[str, str], Any] = {}
    for op in parsed.operations:
        key = (op.op, op.path)
        if key not in allowed or key in found:
            raise _bad("the diff does not have the capture_policy_change grammar")
        found[key] = op.value
    if ("test", _VERSION_PATH) not in found or ("replace", _STATE_PATH) not in found:
        raise _bad("the diff does not have the capture_policy_change grammar")
    base = found[("test", _VERSION_PATH)]
    state = found[("replace", _STATE_PATH)]
    policy = found.get(("replace", _POLICY_PATH))
    if isinstance(base, bool) or not isinstance(base, int) or base < 0:
        raise _bad("version must be 0 or a stored version")
    if not isinstance(state, str) or state not in _STAGE_BY_STATE:
        raise _bad("state must be proposed, active, suspended or retired")
    stage = _STAGE_BY_STATE[state]
    has_body = ("replace", _POLICY_PATH) in found
    if stage == "propose":
        if not has_body or not isinstance(policy, Mapping):
            raise _bad("propose needs the full policy body")
    elif has_body:
        raise _bad("only propose carries a policy body")
    elif base < 1:
        raise _bad("only propose may start from no stored policy")
    return CapturePolicyChangeDiff(
        stage=stage,
        base_version=base,
        policy=cast(Mapping[str, Any], policy) if stage == "propose" else None,
    )


def _normalised_body(body: Mapping[str, Any]) -> CapturePolicy:
    """The proposed body as a policy (server fields stubbed) to validate and compare it."""
    stub = {k: v for k, v in dict(body).items() if k not in _SERVER_FIELDS}
    stub.update(
        schema_version=CAPTURE_POLICY_SCHEMA_VERSION,
        version=1,
        previous_version=None,
        state="proposed",
        approved_intent_id=None,
        approved_audit_id=None,
        effective_from=None,
    )
    return parse_capture_policy(stub)


def _body_digest(policy: CapturePolicy, keys: Sequence[str]) -> str:
    doc = policy.model_dump(mode="json")
    return sha256_digest({k: doc.get(k) for k in sorted(keys)})


class CapturePolicyChangeHandler:
    """Executes ``capture_policy_change`` through PRP-103's governed change function."""

    def __init__(
        self,
        *,
        store: CapturePolicyStore,
        audit: AuditRepository,
        snapshots: PriorStateStore,
        deployment_cloud: str,
        clock: Clock = utc_now,
    ) -> None:
        self._store = store
        self._audit = audit
        self._snapshots = snapshots
        self._cloud = check_cloud(deployment_cloud)
        self._clock = clock

    @property
    def entity_types(self) -> frozenset[str]:
        return _TYPES

    @property
    def action_kinds(self) -> frozenset[str]:
        return _KINDS

    # -- helpers ---------------------------------------------------------------------------

    def _policy_id(self, ctx: PlatformControlContext, target: TargetRef) -> str:
        return neurosphere_target_id(target, CAPTURE_POLICY_ENTITY_TYPE, self._cloud, ctx.scope)

    def _parse(self, request: PlatformControlRequest) -> CapturePolicyChangeDiff:
        try:
            diff = parse_capture_change_diff(request.proposed_diff)
        except InvalidSchemaError as exc:
            raise ActionValidationError(
                ACTION_KIND_MISMATCH,
                "the diff is not a capture_policy_change diff",
                errors=exc.errors,
            ) from None
        if request.target_version != f"v{diff.base_version}":
            raise ActionValidationError(
                ACTION_KIND_MISMATCH, "the target version does not name the diff's version"
            )
        return diff

    async def _stored(
        self, ctx: PlatformControlContext, policy_id: str
    ) -> StoredCapturePolicy | None:
        scope = ctx.scope
        stored = await self._store.get(policy_id, customer_id=scope.customer_id)
        if stored is None:
            return None
        if (
            stored.policy.cloud.root != self._cloud
            or stored.policy.domain not in scope.allowed_domains
        ):
            raise not_found()
        return stored

    async def _resolve(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> tuple[str, CapturePolicyChangeDiff, StoredCapturePolicy | None]:
        require_kind(request, _KINDS, _TYPES)
        policy_id = self._policy_id(ctx, request.target)
        diff = self._parse(request)
        return policy_id, diff, await self._stored(ctx, policy_id)

    def _check(
        self,
        ctx: PlatformControlContext,
        policy_id: str,
        diff: CapturePolicyChangeDiff,
        stored: StoredCapturePolicy | None,
    ) -> str:
        """Version, transition and body checks of the dry run; returns the policy's domain."""
        current_version = 0 if stored is None else stored.policy.version
        if current_version != diff.base_version:
            raise stale("the capture policy changed since the intent was confirmed")
        state = None if stored is None else stored.policy.state
        if state not in CAPTURE_STAGE_ALLOWED_FROM[diff.stage]:
            raise ActionValidationError(
                "capture_policy_transition_refused",
                f"stage {diff.stage} is not allowed from the stored state",
            )
        if diff.policy is None:
            if stored is None:  # unreachable: base 0 is propose-only
                raise not_found()
            return stored.policy.domain
        body = _normalised_body(diff.policy)
        require_cloud(body.cloud.root, self._cloud, ctx.scope)
        if body.policy_id != policy_id or body.customer != ctx.scope.customer_id:
            raise ActionValidationError(
                ACTION_KIND_MISMATCH, "the policy body names another capture policy"
            )
        if body.domain not in ctx.scope.allowed_domains:
            raise not_found()
        if stored is not None and stored.policy.domain != body.domain:
            raise ActionValidationError(
                "capture_policy_identity_changed", "domain_id cannot change"
            )
        return body.domain

    def _evidence(
        self,
        request: PlatformControlRequest,
        policy_id: str,
        diff: CapturePolicyChangeDiff,
        domain: str,
    ) -> dict[str, Any]:
        return evidence(
            request,
            capture_policy_id=policy_id,
            stage=diff.stage,
            base_version=diff.base_version,
            domain_id=domain,
        )

    # -- handler calls ---------------------------------------------------------------------

    async def current_version(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> str | None:
        require_kind(request, _KINDS, _TYPES)
        stored = await self._stored(ctx, self._policy_id(ctx, request.target))
        return None if stored is None else stored.etag

    async def plan(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> PlannedChange:
        policy_id, diff, stored = await self._resolve(ctx, request)
        domain = self._check(ctx, policy_id, diff, stored)
        return PlannedChange(
            target=request.target,
            target_version=request.target_version,
            planned_diff=request.proposed_diff,
            would_change=True,
            evidence=self._evidence(request, policy_id, diff, domain),
        )

    async def apply(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> AppliedChange:
        policy_id, diff, stored = await self._resolve(ctx, request)
        domain = self._check(ctx, policy_id, diff, stored)
        intent_id, audit_id = require_evidence(ctx)
        scope = ctx.scope
        # The prior record (a configuration body, never content) is kept BEFORE the write, so a
        # crash after the write can still roll back; the token only names the snapshot.
        key = await record_prior_state(
            self._snapshots,
            ctx,
            CAPTURE_POLICY_CHANGE_KIND,
            intent_id,
            {
                "target_id": request.target.canonical_id,
                "capture_policy_id": policy_id,
                "prior": None if stored is None else stored.policy.model_dump(mode="json"),
            },
        )
        change = CapturePolicyChange(
            stage=diff.stage,
            capture_policy_id=policy_id,
            customer_id=scope.customer_id,
            base_version=None if diff.base_version == 0 else diff.base_version,
            approved_intent_id=intent_id,
            policy=None if diff.policy is None else dict(diff.policy),
        )
        written = await apply_capture_policy_change(
            self._store,
            change,
            audit_id,
            audit=self._audit,
            ctx=AuditContext.from_scope(
                scope,
                correlation_id=ctx.correlation_id,
                operation=OPERATION_APPLY,
                channel="worker",
                intent_id=intent_id,
            ),
            clock=self._clock,
        )
        token = encode_token(
            CAPTURE_POLICY_CHANGE_KIND,
            {
                "target_id": request.target.canonical_id,
                "capture_policy_id": policy_id,
                "snapshot_key": key,
                "version_after": written.version,
            },
        )
        dumped = written.model_dump(mode="json")
        stamped = self._evidence(request, policy_id, diff, domain)
        stamped.update(
            version_after=written.version,
            state=written.state,
            approved_intent_id=dumped.get("approved_intent_id"),
            approved_audit_id=dumped.get("approved_audit_id"),
        )
        return AppliedChange(
            target=request.target,
            version_before=request.target_version,
            version_after=f"v{written.version}",
            applied_diff=request.proposed_diff,
            rollback_token=token,
            evidence=stamped,
        )

    async def read_back(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> ReadBack:
        require_kind(request, _KINDS, _TYPES)
        policy_id = self._policy_id(ctx, request.target)
        diff = self._parse(request)
        policy = await read_back_capture_policy(
            self._store, policy_id, customer_id=ctx.scope.customer_id
        )
        if policy.cloud.root != self._cloud or policy.domain not in ctx.scope.allowed_domains:
            raise not_found()
        dumped = policy.model_dump(mode="json")
        observed: dict[str, Any] = {
            "version": policy.version,
            "state": policy.state,
            "approved_intent_id": dumped.get("approved_intent_id"),
            "approved_audit_id": dumped.get("approved_audit_id"),
        }
        checks: list[ReadBackCheck] = [
            # ``test /version`` named the base; the change writes exactly the next version.
            check("test", _VERSION_PATH, diff.base_version + 1, policy.version),
            check("replace", _STATE_PATH, _STATE_BY_STAGE[diff.stage], policy.state),
        ]
        if diff.policy is not None:
            keys = [k for k in diff.policy if k not in _SERVER_FIELDS]
            wanted = _body_digest(_normalised_body(diff.policy), keys)
            observed["policy_digest"] = _body_digest(policy, keys)
            checks.append(check("replace", _POLICY_PATH, wanted, observed["policy_digest"]))
        if diff.stage == "activate":
            checks.append(
                check("test", "/approved_intent_id", ctx.intent_id, observed["approved_intent_id"])
            )
            checks.append(
                check("test", "/approved_audit_id", ctx.audit_id, observed["approved_audit_id"])
            )
        return ReadBack(
            target=request.target,
            observed_state=observed,
            observed_version=f"v{policy.version}",
            checks=tuple(checks),
        )

    async def rollback(
        self, ctx: PlatformControlContext, target: TargetRef, rollback_token: str
    ) -> RollbackOutcome:
        body = decode_token(rollback_token, _KINDS)
        policy_id = self._policy_id(ctx, target)
        if (
            token_field(body, "target_id", str) != target.canonical_id
            or token_field(body, "capture_policy_id", str) != policy_id
        ):
            raise InvalidSchemaError(
                "the token names another target", reason=ROLLBACK_TOKEN_INVALID
            )
        version_after = token_field(body, "version_after", int)
        snapshot = await load_prior_state(self._snapshots, ctx, body, target.canonical_id)
        prior = snapshot.get("prior")
        if snapshot.get("capture_policy_id") != policy_id or (
            prior is not None and not isinstance(prior, dict)
        ):
            raise InvalidSchemaError(
                "the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID
            )
        stored = await self._stored(ctx, policy_id)
        if stored is None:
            raise not_found()
        require_intent_domain(ctx, stored.policy.domain)
        if stored.policy.version != version_after:
            # Already rolled back, or a later change moved the policy: undoing it would be wrong.
            return RollbackOutcome(target=target, status="not_needed")
        current = stored.policy.model_dump(mode="json")
        base: dict[str, Any] = dict(prior) if prior is not None else {**current, "state": "retired"}
        for name in ("capture_policy_id", "cloud", "customer_id", "domain_id"):
            if base.get(name) != current.get(name):
                raise InvalidSchemaError(
                    "the token names another policy", reason=ROLLBACK_TOKEN_INVALID
                )
        restored = parse_capture_policy(
            {
                **base,
                "version": stored.policy.version + 1,
                "previous_version": stored.policy.version,
            }
        )
        written = await self._store.replace(restored, if_match=stored.etag)
        return RollbackOutcome(
            target=target, status="rolled_back", version_after=f"v{written.policy.version}"
        )
