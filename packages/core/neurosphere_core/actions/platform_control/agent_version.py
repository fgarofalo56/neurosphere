"""``agent_version_approve`` / ``agent_version_suspend``: the approval block of an AgentVersion.

PRP-108 defines the diff grammar here (a later item re-exports it from
``neurosphere_core.catalog.approval``). Target: the AgentVersion's catalog canonical id
(entity type ``agent_version``); target version: the entity's catalog ``etag``, so any change to
the entity after the maker confirmed is ``stale_version``.

``agent_version_approve``::

    [{"op": "test",    "path": "/lifecycle_status",        "value": "draft" | "active"},
     {"op": "replace", "path": "/approval/state",          "value": "approved"},
     {"op": "replace", "path": "/lifecycle_status",        "value": "active"},  # iff draft
     {"op": "replace", "path": "/approval/policy_id",      "value": <policy slug> | null},
     {"op": "replace", "path": "/approval/policy_version", "value": <int >= 1> | null}]

``agent_version_suspend`` (the lifecycle is tested, never changed)::

    [{"op": "test",    "path": "/lifecycle_status",     "value": <current lifecycle_status>},
     {"op": "replace", "path": "/approval/state",       "value": "suspended"},
     {"op": "replace", "path": "/approval/reason_code", "value": <snake_case reason>}]

Each operation appears once, in any order; ``policy_id`` and ``policy_version`` are both set or
both null. Apply writes the approval block through
:meth:`~neurosphere_core.catalog.protocol.CatalogRepository.update_entity` under the caller's
scope and the confirmed ETag, stamping ``intent_id``, ``audit_id``, ``decided_by``,
``decided_at`` and the policy version; approve also moves ``lifecycle_status`` ``draft`` ->
``active``. The prior approval block and lifecycle are recorded in a
:class:`~neurosphere_core.actions.platform_control.snapshots.PriorStateStore` before the write;
the token holds the target, the snapshot key and a digest of the ETag written. Rollback restores
the prior approval block and lifecycle unless a later write moved the entity (``not_needed``); a
missing snapshot is ``rollback_unavailable``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, cast

from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from pydantic import ValidationError

from neurosphere_core.actions.errors import ActionValidationError
from neurosphere_core.actions.hashing import validate_proposed_diff
from neurosphere_core.actions.platform_control._common import (
    Clock,
    check,
    check_cloud,
    decode_token,
    digest_of,
    encode_token,
    evidence,
    load_prior_state,
    not_found,
    record_prior_state,
    require_cloud,
    require_evidence,
    require_intent_domain,
    require_kind,
    stale,
    timestamp,
    token_field,
    utc_now,
)
from neurosphere_core.actions.platform_control.protocol import (
    ACTION_KIND_MISMATCH,
    APPROVAL_UNCHANGED,
    INVALID_TARGET_ID,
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
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = [
    "AGENT_VERSION_APPROVE_KIND",
    "AGENT_VERSION_ENTITY_TYPE",
    "AGENT_VERSION_SUSPEND_KIND",
    "BAD_AGENT_VERSION_DIFF",
    "AgentVersionApproveDiff",
    "AgentVersionHandler",
    "AgentVersionSuspendDiff",
    "agent_version_target",
    "agent_version_target_version",
    "build_approve_diff",
    "build_suspend_diff",
    "parse_agent_version_approve_diff",
    "parse_agent_version_suspend_diff",
]

AGENT_VERSION_APPROVE_KIND: Final = "agent_version_approve"
AGENT_VERSION_SUSPEND_KIND: Final = "agent_version_suspend"
AGENT_VERSION_ENTITY_TYPE: Final = "agent_version"
BAD_AGENT_VERSION_DIFF: Final = "bad_agent_version_diff"

_LIFECYCLE: Final = "/lifecycle_status"
_STATE: Final = "/approval/state"
_POLICY_ID: Final = "/approval/policy_id"
_POLICY_VERSION: Final = "/approval/policy_version"
_REASON: Final = "/approval/reason_code"
_APPROVABLE: Final = frozenset({"draft", "active"})
_LIFECYCLES: Final = frozenset({"draft", "active", "deprecated", "retired"})
_SLUG: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_REASON_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_KINDS: Final = frozenset({AGENT_VERSION_APPROVE_KIND, AGENT_VERSION_SUSPEND_KIND})
_TYPES: Final = frozenset({AGENT_VERSION_ENTITY_TYPE})


@dataclass(frozen=True, slots=True)
class AgentVersionApproveDiff:
    """A parsed ``agent_version_approve`` diff."""

    lifecycle_before: str
    activate: bool
    policy_id: str | None
    policy_version: int | None


@dataclass(frozen=True, slots=True)
class AgentVersionSuspendDiff:
    """A parsed ``agent_version_suspend`` diff."""

    lifecycle_status: str
    reason_code: str


def _bad(detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(
        detail, errors=[ValidationIssue("/proposed_diff", detail)], reason=BAD_AGENT_VERSION_DIFF
    )


def _diff(operations: list[dict[str, Any]]) -> ProposedDiff:
    diff = ProposedDiff(
        format="json_patch",
        operations=[PatchOperation.model_validate(op) for op in operations],
    )
    validate_proposed_diff(diff)
    return diff


def _coerce(diff: ProposedDiff | Mapping[str, Any]) -> ProposedDiff:
    if isinstance(diff, ProposedDiff):
        parsed = diff
    else:
        try:
            parsed = ProposedDiff.model_validate(dict(diff))
        except (ValidationError, TypeError, ValueError):
            raise _bad("proposed_diff is not an RFC 6902 JSON Patch") from None
    validate_proposed_diff(parsed)
    return parsed


def _values(
    diff: ProposedDiff, required: frozenset[tuple[str, str]], optional: frozenset[tuple[str, str]]
) -> dict[tuple[str, str], Any]:
    found: dict[tuple[str, str], Any] = {}
    for op in diff.operations:
        key = (op.op, op.path)
        if key not in required | optional or key in found:
            raise _bad("the diff does not have the agent version grammar")
        found[key] = op.value
    if not required <= set(found):
        raise _bad("the diff does not have the agent version grammar")
    return found


def _check_policy(policy_id: object, policy_version: object) -> tuple[str | None, int | None]:
    if policy_id is None and policy_version is None:
        return None, None
    if not isinstance(policy_id, str) or not _SLUG.fullmatch(policy_id):
        raise _bad("policy_id must be a policy slug or null")
    if (
        isinstance(policy_version, bool)
        or not isinstance(policy_version, int)
        or policy_version < 1
    ):
        raise _bad("policy_version must be a positive integer or null")
    return policy_id, policy_version


def agent_version_target(entity: AgentVersion) -> TargetRef:
    """The ``agent_version`` target: the entity's catalog canonical id."""
    return TargetRef(canonical_id=entity.id, entity_type=AGENT_VERSION_ENTITY_TYPE)


def agent_version_target_version(entity: AgentVersion) -> str:
    """The entity's catalog ``etag``: the intent binds to that exact stored state."""
    return entity.etag.root


def build_approve_diff(
    lifecycle_status: str, *, policy_id: str | None = None, policy_version: int | None = None
) -> ProposedDiff:
    """The approve diff for an entity in ``lifecycle_status`` (``draft`` or ``active``)."""
    if lifecycle_status not in _APPROVABLE:
        raise _bad("only a draft or active agent version can be approved")
    pid, pver = _check_policy(policy_id, policy_version)
    operations: list[dict[str, Any]] = [
        {"op": "test", "path": _LIFECYCLE, "value": lifecycle_status},
        {"op": "replace", "path": _STATE, "value": "approved"},
    ]
    if lifecycle_status == "draft":
        operations.append({"op": "replace", "path": _LIFECYCLE, "value": "active"})
    operations.append({"op": "replace", "path": _POLICY_ID, "value": pid})
    operations.append({"op": "replace", "path": _POLICY_VERSION, "value": pver})
    return _diff(operations)


def build_suspend_diff(lifecycle_status: str, reason_code: str) -> ProposedDiff:
    """The suspend diff: approval ``suspended`` with a reason code, lifecycle unchanged."""
    if lifecycle_status not in _LIFECYCLES:
        raise _bad("unknown lifecycle_status")
    if not isinstance(reason_code, str) or not _REASON_CODE.fullmatch(reason_code):
        raise _bad("reason_code must be snake_case")
    return _diff(
        [
            {"op": "test", "path": _LIFECYCLE, "value": lifecycle_status},
            {"op": "replace", "path": _STATE, "value": "suspended"},
            {"op": "replace", "path": _REASON, "value": reason_code},
        ]
    )


_APPROVE_REQUIRED: Final = frozenset(
    {
        ("test", _LIFECYCLE),
        ("replace", _STATE),
        ("replace", _POLICY_ID),
        ("replace", _POLICY_VERSION),
    }
)
_APPROVE_OPTIONAL: Final = frozenset({("replace", _LIFECYCLE)})
_SUSPEND_REQUIRED: Final = frozenset(
    {("test", _LIFECYCLE), ("replace", _STATE), ("replace", _REASON)}
)


def parse_agent_version_approve_diff(
    diff: ProposedDiff | Mapping[str, Any],
) -> AgentVersionApproveDiff:
    """Strict inverse of :func:`build_approve_diff`."""
    values = _values(_coerce(diff), _APPROVE_REQUIRED, _APPROVE_OPTIONAL)
    before = values[("test", _LIFECYCLE)]
    if not isinstance(before, str) or before not in _APPROVABLE:
        raise _bad("only a draft or active agent version can be approved")
    if values[("replace", _STATE)] != "approved":
        raise _bad("approve sets the approval state to approved")
    activate = ("replace", _LIFECYCLE) in values
    if activate != (before == "draft"):
        raise _bad("approve activates a draft and only a draft")
    if activate and values[("replace", _LIFECYCLE)] != "active":
        raise _bad("approve activates a draft and only a draft")
    pid, pver = _check_policy(values[("replace", _POLICY_ID)], values[("replace", _POLICY_VERSION)])
    return AgentVersionApproveDiff(
        lifecycle_before=before, activate=activate, policy_id=pid, policy_version=pver
    )


def parse_agent_version_suspend_diff(
    diff: ProposedDiff | Mapping[str, Any],
) -> AgentVersionSuspendDiff:
    """Strict inverse of :func:`build_suspend_diff`."""
    values = _values(_coerce(diff), _SUSPEND_REQUIRED, frozenset())
    lifecycle = values[("test", _LIFECYCLE)]
    reason = values[("replace", _REASON)]
    if not isinstance(lifecycle, str) or lifecycle not in _LIFECYCLES:
        raise _bad("unknown lifecycle_status")
    if values[("replace", _STATE)] != "suspended":
        raise _bad("suspend sets the approval state to suspended")
    if not isinstance(reason, str) or not _REASON_CODE.fullmatch(reason):
        raise _bad("reason_code must be snake_case")
    return AgentVersionSuspendDiff(lifecycle_status=lifecycle, reason_code=reason)


AgentVersionDiff = AgentVersionApproveDiff | AgentVersionSuspendDiff


class AgentVersionHandler:
    """Approves or suspends an agent version through the catalog repository."""

    def __init__(
        self,
        *,
        catalog: CatalogRepository,
        snapshots: PriorStateStore,
        deployment_cloud: str,
        clock: Clock = utc_now,
    ) -> None:
        self._catalog = catalog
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

    def _parse(self, request: PlatformControlRequest) -> AgentVersionDiff:
        parser = (
            parse_agent_version_approve_diff
            if request.action_kind == AGENT_VERSION_APPROVE_KIND
            else parse_agent_version_suspend_diff
        )
        try:
            return parser(request.proposed_diff)
        except InvalidSchemaError as exc:
            raise ActionValidationError(
                ACTION_KIND_MISMATCH,
                f"the diff is not an {request.action_kind} diff",
                errors=exc.errors,
            ) from None

    async def _load(self, ctx: PlatformControlContext, target: TargetRef) -> AgentVersion:
        require_cloud(target.canonical_id, self._cloud, ctx.scope)
        parts = target.canonical_id.split(":", 4)
        if len(parts) != 5 or parts[3] != AGENT_VERSION_ENTITY_TYPE:
            raise ActionValidationError(INVALID_TARGET_ID, "not an agent version canonical id")
        entity = await self._catalog.get_entity(ctx.scope, target.canonical_id)
        if not isinstance(entity, AgentVersion):
            raise not_found()
        return entity

    async def _resolve(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> tuple[AgentVersionDiff, AgentVersion]:
        require_kind(request, _KINDS, _TYPES)
        entity = await self._load(ctx, request.target)
        return self._parse(request), entity

    def _check(
        self, request: PlatformControlRequest, diff: AgentVersionDiff, entity: AgentVersion
    ) -> None:
        if entity.etag.root != request.target_version:
            raise stale("the agent version changed since the intent was confirmed")
        lifecycle = entity.lifecycle_status.root
        state = entity.approval.state.root if entity.approval is not None else None
        if isinstance(diff, AgentVersionApproveDiff):
            if lifecycle != diff.lifecycle_before:
                raise stale("the agent version's lifecycle changed since the intent was confirmed")
            prior_policy = (
                (
                    entity.approval.policy_id.root if entity.approval.policy_id else None,
                    entity.approval.policy_version.root if entity.approval.policy_version else None,
                )
                if entity.approval is not None
                else (None, None)
            )
            if (
                state == "approved"
                and not diff.activate
                and prior_policy == (diff.policy_id, diff.policy_version)
            ):
                raise ActionValidationError(APPROVAL_UNCHANGED, "the version is already approved")
        else:
            if lifecycle != diff.lifecycle_status:
                raise stale("the agent version's lifecycle changed since the intent was confirmed")
            if state == "suspended":
                raise ActionValidationError(APPROVAL_UNCHANGED, "the version is already suspended")

    def _evidence(
        self, request: PlatformControlRequest, diff: AgentVersionDiff, entity: AgentVersion
    ) -> dict[str, Any]:
        prior = entity.approval.state.root if entity.approval is not None else None
        extra: dict[str, Any] = {
            "domain_id": entity.domain_id.root,
            "approval_state_before": prior,
            "lifecycle_before": entity.lifecycle_status.root,
        }
        if isinstance(diff, AgentVersionApproveDiff):
            extra.update(
                approval_state_after="approved",
                lifecycle_after="active" if diff.activate else diff.lifecycle_before,
                policy_id=diff.policy_id,
                policy_version=diff.policy_version,
            )
        else:
            extra.update(
                approval_state_after="suspended",
                lifecycle_after=diff.lifecycle_status,
                reason_code=diff.reason_code,
            )
        return evidence(request, **extra)

    def _approval_block(
        self,
        ctx: PlatformControlContext,
        diff: AgentVersionDiff,
        entity: AgentVersion,
        intent_id: str,
        audit_id: str,
    ) -> dict[str, Any]:
        prior = entity.approval.model_dump(mode="json") if entity.approval is not None else {}
        block: dict[str, Any] = {
            "state": "approved",
            "requested_at": prior.get("requested_at"),
            "decided_at": timestamp(self._clock()),
            "decided_by": ctx.decided_by,
            "intent_id": intent_id,
            "audit_id": audit_id,
            "policy_id": None,
            "policy_version": None,
            "reason_code": None,
        }
        if isinstance(diff, AgentVersionApproveDiff):
            block.update(policy_id=diff.policy_id, policy_version=diff.policy_version)
        else:
            block.update(
                state="suspended",
                policy_id=prior.get("policy_id"),
                policy_version=prior.get("policy_version"),
                reason_code=diff.reason_code,
            )
        return block

    # -- handler calls ---------------------------------------------------------------------

    async def current_version(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> str | None:
        require_kind(request, _KINDS, _TYPES)
        entity = await self._load(ctx, request.target)
        return entity.etag.root

    async def plan(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> PlannedChange:
        diff, entity = await self._resolve(ctx, request)
        self._check(request, diff, entity)
        return PlannedChange(
            target=request.target,
            target_version=request.target_version,
            planned_diff=request.proposed_diff,
            would_change=True,
            evidence=self._evidence(request, diff, entity),
        )

    async def apply(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> AppliedChange:
        diff, entity = await self._resolve(ctx, request)
        self._check(request, diff, entity)
        intent_id, audit_id = require_evidence(ctx)
        body = entity.model_dump(mode="json")
        prior_approval = body.get("approval")
        prior_lifecycle = body["lifecycle_status"]
        approval = self._approval_block(ctx, diff, entity, intent_id, audit_id)
        body["approval"] = approval
        if isinstance(diff, AgentVersionApproveDiff) and diff.activate:
            body["lifecycle_status"] = "active"
        body["updated_at"] = max(str(body["updated_at"]), str(approval["decided_at"]))
        # The prior approval block (person ids up to 512 characters) is kept BEFORE the write;
        # the token names the snapshot and a digest of the ETag written, so it stays bounded.
        key = await record_prior_state(
            self._snapshots,
            ctx,
            request.action_kind,
            intent_id,
            {
                "target_id": request.target.canonical_id,
                "prior_approval": prior_approval,
                "prior_lifecycle": prior_lifecycle,
            },
        )
        updated = await self._catalog.update_entity(
            ctx.scope, AgentVersion.model_validate(body), entity.etag.root
        )
        if not isinstance(updated, AgentVersion):  # the repository returns the same type
            raise not_found()
        token = encode_token(
            request.action_kind,
            {
                "target_id": request.target.canonical_id,
                "snapshot_key": key,
                "etag_after": digest_of(updated.etag.root),
            },
        )
        stamped = self._evidence(request, diff, entity)
        stamped.update(
            intent_id=intent_id,
            audit_id=audit_id,
            decided_by=approval["decided_by"],
            decided_at=approval["decided_at"],
        )
        return AppliedChange(
            target=request.target,
            version_before=request.target_version,
            version_after=updated.etag.root,
            applied_diff=request.proposed_diff,
            rollback_token=token,
            evidence=stamped,
        )

    async def read_back(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> ReadBack:
        diff, entity = await self._resolve(ctx, request)
        approval = entity.approval.model_dump(mode="json") if entity.approval is not None else {}
        lifecycle = entity.lifecycle_status.root
        observed: dict[str, Any] = {
            "lifecycle_status": lifecycle,
            "approval": {
                "state": approval.get("state"),
                "decided_at": approval.get("decided_at"),
                "intent_id": approval.get("intent_id"),
                "audit_id": approval.get("audit_id"),
                "policy_id": approval.get("policy_id"),
                "policy_version": approval.get("policy_version"),
                "reason_code": approval.get("reason_code"),
            },
        }
        checks: list[ReadBackCheck] = []
        if isinstance(diff, AgentVersionApproveDiff):
            checks.append(check("replace", _STATE, "approved", approval.get("state")))
            checks.append(
                check(
                    "replace" if diff.activate else "test",
                    _LIFECYCLE,
                    "active",
                    lifecycle,
                )
            )
            checks.append(check("replace", _POLICY_ID, diff.policy_id, approval.get("policy_id")))
            checks.append(
                check(
                    "replace", _POLICY_VERSION, diff.policy_version, approval.get("policy_version")
                )
            )
        else:
            checks.append(check("replace", _STATE, "suspended", approval.get("state")))
            checks.append(check("test", _LIFECYCLE, diff.lifecycle_status, lifecycle))
            checks.append(check("replace", _REASON, diff.reason_code, approval.get("reason_code")))
        if ctx.intent_id is not None:
            checks.append(
                check("test", "/approval/intent_id", ctx.intent_id, approval.get("intent_id"))
            )
        if ctx.audit_id is not None:
            checks.append(
                check("test", "/approval/audit_id", ctx.audit_id, approval.get("audit_id"))
            )
        return ReadBack(
            target=request.target,
            observed_state=observed,
            observed_version=entity.etag.root,
            checks=tuple(checks),
        )

    async def rollback(
        self, ctx: PlatformControlContext, target: TargetRef, rollback_token: str
    ) -> RollbackOutcome:
        body = decode_token(rollback_token, _KINDS)
        if token_field(body, "target_id", str) != target.canonical_id:
            raise InvalidSchemaError(
                "the token names another target", reason=ROLLBACK_TOKEN_INVALID
            )
        etag_after = token_field(body, "etag_after", str)
        snapshot = await load_prior_state(self._snapshots, ctx, body, target.canonical_id)
        prior_lifecycle = snapshot.get("prior_lifecycle")
        prior_approval = snapshot.get("prior_approval")
        if prior_lifecycle not in _LIFECYCLES or (
            prior_approval is not None and not isinstance(prior_approval, dict)
        ):
            raise InvalidSchemaError(
                "the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID
            )
        entity = await self._load(ctx, target)
        require_intent_domain(ctx, entity.domain_id.root)
        if digest_of(entity.etag.root) != etag_after:
            # Already rolled back, or a later write moved the entity: undoing it would be wrong.
            return RollbackOutcome(target=target, status="not_needed")
        doc = entity.model_dump(mode="json")
        doc["approval"] = cast(Mapping[str, Any] | None, prior_approval)
        doc["lifecycle_status"] = prior_lifecycle
        doc["updated_at"] = max(str(doc["updated_at"]), timestamp(self._clock()))
        restored = await self._catalog.update_entity(
            ctx.scope, AgentVersion.model_validate(doc), entity.etag.root
        )
        version_after = str(restored.model_dump(mode="json")["etag"])
        return RollbackOutcome(target=target, status="rolled_back", version_after=version_after)
