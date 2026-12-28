"""``governance_policy_publish``: publish or retire one policy version (PRP-108 criterion 3).

Target ``<cloud>:<customer>:neurosphere:governance_policy:<policy_id>``, target version
``v<policy_version>`` and the diff of :func:`~neurosphere_core.governance.policy.publish_diff`,
exactly as the policy API drafts it (``test /policy_version``, ``test /policy_digest``,
``replace /status`` ``published`` | ``retired``). The intent carries the version and its digest,
not a store ETag: the dry run reloads that version and refuses it ``stale_version`` when the
digest or status moved since the maker confirmed.

Apply is :meth:`PolicyLifecycle.publish` (or ``retire``), which audits itself
(``govpolicy.publish``) and stamps ``published_intent_id`` / ``published_audit_id`` (the
lifecycle's own before-record id). Read-back matches only when the definition AND the catalog
``Policy`` projection both show the version. Rollback of a publish retires the version again
(the projection falls back to a version that is still published, or becomes ``deprecated``) and
restores the bindings' modes. The prior modes are recorded in a
:class:`~neurosphere_core.actions.platform_control.snapshots.PriorStateStore` before the write
(the token holds only ids, the version and the snapshot key, so it stays within 1024 characters
whatever the binding count), together with the ids of the bindings this publish creates (binding
ids are deterministic, so they are known before the write). Rollback turns exactly those ``off``;
a binding a later version of the policy created is left alone. A missing snapshot is
``rollback_unavailable``. The shipped store has no published -> draft transition, so a
rolled-back version reads ``retired``, never ``draft``. A retire cannot be undone
(``rollback_unavailable``: a retired version stays retired).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from neurosphere_contracts.actions.v1.target_ref import TargetRef

from neurosphere_core.actions.errors import ActionValidationError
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
    principal_id,
    record_prior_state,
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
    ROLLBACK_UNAVAILABLE,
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
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    InvalidSchemaError,
)
from neurosphere_core.governance.policy.actions import (
    GOVERNANCE_POLICY_PUBLISH_KIND,
    PublishDiff,
    parse_publish_diff,
    policy_digest,
)
from neurosphere_core.governance.policy.ids import (
    GOVERNANCE_POLICY_ENTITY_TYPE,
    binding_id_for,
    policy_entity_canonical_id,
)
from neurosphere_core.governance.policy.lifecycle import (
    LifecycleAuditContext,
    PolicyLifecycle,
    binding_points_for,
)
from neurosphere_core.governance.policy.models import EnforcementModeName
from neurosphere_core.governance.policy.store import (
    BindingStore,
    PolicyDefinitionStore,
    StoredPolicy,
)

__all__ = ["GovernancePolicyPublishHandler"]

_REQUIRED_STATUS: Final = {"publish": "draft", "retire": "published"}
_RESULT_STATUS: Final = {"publish": "published", "retire": "retired"}
_KINDS: Final = frozenset({GOVERNANCE_POLICY_PUBLISH_KIND})
_TYPES: Final = frozenset({GOVERNANCE_POLICY_ENTITY_TYPE})
_MODES: Final[dict[str, EnforcementModeName]] = {
    "off": "off",
    "audit": "audit",
    "enforce": "enforce",
}


class GovernancePolicyPublishHandler:
    """Publishes or retires a policy version through :class:`PolicyLifecycle`."""

    def __init__(
        self,
        *,
        policies: PolicyDefinitionStore,
        bindings: BindingStore,
        lifecycle: PolicyLifecycle,
        catalog: CatalogRepository,
        snapshots: PriorStateStore,
        deployment_cloud: str,
        clock: Clock = utc_now,
    ) -> None:
        self._policies = policies
        self._bindings = bindings
        self._lifecycle = lifecycle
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

    def _parse(self, request: PlatformControlRequest) -> PublishDiff:
        try:
            diff = parse_publish_diff(request.proposed_diff)
        except InvalidSchemaError as exc:
            raise ActionValidationError(
                ACTION_KIND_MISMATCH,
                "the diff is not a governance_policy_publish diff",
                errors=exc.errors,
            ) from None
        if request.target_version != f"v{diff.policy_version}":
            raise ActionValidationError(
                ACTION_KIND_MISMATCH, "the target version does not name the diff's version"
            )
        return diff

    async def _resolve(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> tuple[str, PublishDiff, StoredPolicy]:
        require_kind(request, _KINDS, _TYPES)
        scope = ctx.scope
        policy_id = neurosphere_target_id(
            request.target, GOVERNANCE_POLICY_ENTITY_TYPE, self._cloud, scope
        )
        diff = self._parse(request)
        stored = await self._policies.get(scope.customer_id, policy_id, version=diff.policy_version)
        if (
            stored is None
            or stored.policy.cloud.root != self._cloud
            or stored.policy.domain_id.root not in scope.allowed_domains
        ):
            raise not_found()
        return policy_id, diff, stored

    def _check_current(self, diff: PublishDiff, stored: StoredPolicy) -> None:
        if policy_digest(stored.policy) != diff.policy_digest:
            raise stale("the policy version changed since the intent was confirmed")
        if stored.policy.status != _REQUIRED_STATUS[diff.stage]:
            raise stale("the policy version is no longer in the state the stage needs")

    def _evidence(
        self, request: PlatformControlRequest, diff: PublishDiff, stored: StoredPolicy
    ) -> dict[str, Any]:
        return evidence(
            request,
            policy_id=stored.policy.policy_id.root,
            policy_version=diff.policy_version,
            policy_digest=diff.policy_digest,
            stage=diff.stage,
            domain_id=stored.policy.domain_id.root,
        )

    # -- handler calls ---------------------------------------------------------------------

    async def current_version(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> str | None:
        _, _, stored = await self._resolve(ctx, request)
        return stored.etag

    async def plan(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> PlannedChange:
        _, diff, stored = await self._resolve(ctx, request)
        self._check_current(diff, stored)
        if diff.stage == "publish":
            self._lifecycle.check_publishable(stored.policy)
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
        policy_id, diff, stored = await self._resolve(ctx, request)
        self._check_current(diff, stored)
        intent_id, _ = require_evidence(ctx)
        scope = ctx.scope
        before = await self._bindings.list(
            scope.customer_id, policy_id=policy_id, domain_ids=scope.allowed_domains
        )
        prior_modes: dict[str, Any] = {
            b.binding.binding_id.root: (b.binding.mode.root if b.binding.mode else "audit")
            for b in before
        }
        created_ids = (
            sorted(
                {
                    binding_id_for(scope.customer_id, policy_id, point, None)
                    for point in binding_points_for(stored.policy)
                }
                - prior_modes.keys()
            )
            if diff.stage == "publish"
            else []
        )
        # Every binding's prior mode is kept BEFORE the write (it grows with the binding count,
        # so it never goes in the token); a crash after the write can still roll back.
        key = await record_prior_state(
            self._snapshots,
            ctx,
            GOVERNANCE_POLICY_PUBLISH_KIND,
            intent_id,
            {
                "target_id": request.target.canonical_id,
                "policy_id": policy_id,
                "policy_version": diff.policy_version,
                "stage": diff.stage,
                "prior_modes": prior_modes,
                "created_binding_ids": created_ids,
            },
        )
        audit_ctx = LifecycleAuditContext(
            scope=scope, correlation_id=ctx.correlation_id, intent_id=intent_id
        )
        if diff.stage == "publish":
            outcome = await self._lifecycle.publish(
                policy_id,
                diff.policy_version,
                expected_etag=stored.etag,
                audit_ctx=audit_ctx,
                expected_digest=diff.policy_digest,
            )
        else:
            outcome = await self._lifecycle.retire(
                policy_id,
                diff.policy_version,
                expected_etag=stored.etag,
                audit_ctx=audit_ctx,
                expected_digest=diff.policy_digest,
            )
        published = outcome.stored.policy
        token = encode_token(
            GOVERNANCE_POLICY_PUBLISH_KIND,
            {
                "target_id": request.target.canonical_id,
                "stage": diff.stage,
                "policy_id": policy_id,
                "policy_version": diff.policy_version,
                "snapshot_key": key,
            },
        )
        stamped = self._evidence(request, diff, stored)
        stamped.update(
            published_intent_id=(
                published.published_intent_id.root if published.published_intent_id else None
            ),
            published_audit_id=(
                published.published_audit_id.root if published.published_audit_id else None
            ),
            lifecycle_audit_id=outcome.audit_id,
            projection=outcome.projection.reason_code or outcome.projection.action,
            bindings=len(outcome.bindings),
        )
        return AppliedChange(
            target=request.target,
            version_before=request.target_version,
            version_after=outcome.stored.etag,
            applied_diff=request.proposed_diff,
            rollback_token=token,
            evidence=stamped,
        )

    async def read_back(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> ReadBack:
        _, diff, stored = await self._resolve(ctx, request)
        policy = stored.policy
        entity = await self._catalog.get_entity(
            ctx.scope,
            policy_entity_canonical_id(self._cloud, policy.customer_id.root, policy.policy_id.root),
        )
        projected = entity.model_dump(mode="json") if entity is not None else {}
        catalog_version = projected.get("policy_version")
        catalog_status = projected.get("lifecycle_status")
        published_intent = policy.published_intent_id.root if policy.published_intent_id else None
        observed: dict[str, Any] = {
            "policy_version": policy.policy_version,
            "policy_digest": policy_digest(policy),
            "status": policy.status,
            "published_intent_id": published_intent,
            "catalog_policy": {
                "policy_version": catalog_version,
                "lifecycle_status": catalog_status,
            },
        }
        checks: list[ReadBackCheck] = [
            check("test", "/policy_version", diff.policy_version, policy.policy_version),
            check("test", "/policy_digest", diff.policy_digest, observed["policy_digest"]),
            check("replace", "/status", _RESULT_STATUS[diff.stage], policy.status),
        ]
        shows_version = catalog_version == str(diff.policy_version) and catalog_status == "active"
        if diff.stage == "publish":
            checks.append(check("test", "/catalog_policy/shows_version", True, shows_version))
            if ctx.intent_id is not None:
                checks.append(
                    check("test", "/published_intent_id", ctx.intent_id, published_intent)
                )
        else:
            checks.append(check("test", "/catalog_policy/shows_version", False, shows_version))
        return ReadBack(
            target=request.target,
            observed_state=observed,
            observed_version=f"v{policy.policy_version}",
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
        policy_id = neurosphere_target_id(
            target, GOVERNANCE_POLICY_ENTITY_TYPE, self._cloud, ctx.scope
        )
        if token_field(body, "policy_id", str) != policy_id:
            raise InvalidSchemaError(
                "the token names another policy", reason=ROLLBACK_TOKEN_INVALID
            )
        version = token_field(body, "policy_version", int)
        stage = token_field(body, "stage", str)
        if stage != "publish":
            raise CapabilityUnavailableError(
                ROLLBACK_UNAVAILABLE, "a retired policy version stays retired"
            )
        snapshot = await load_prior_state(self._snapshots, ctx, body, target.canonical_id)
        prior_modes = snapshot.get("prior_modes")
        if (
            snapshot.get("policy_id") != policy_id
            or snapshot.get("policy_version") != version
            or snapshot.get("stage") != stage
            or not isinstance(prior_modes, dict)
        ):
            raise InvalidSchemaError(
                "the snapshot names another change", reason=ROLLBACK_TOKEN_INVALID
            )
        scope = ctx.scope
        created = await self._created_ids(ctx, snapshot, policy_id, prior_modes)
        stored = await self._policies.get(scope.customer_id, policy_id, version=version)
        if stored is None or stored.policy.domain_id.root not in scope.allowed_domains:
            raise not_found()
        require_intent_domain(ctx, stored.policy.domain_id.root)
        changed = False
        version_after: str | None = None
        if stored.policy.status == "published":
            outcome = await self._lifecycle.retire(
                policy_id,
                version,
                expected_etag=stored.etag,
                audit_ctx=LifecycleAuditContext(
                    scope=scope, correlation_id=ctx.correlation_id, intent_id=ctx.intent_id
                ),
            )
            version_after = outcome.stored.etag
            changed = True
        wanted: dict[str, str] = {str(k): str(v) for k, v in prior_modes.items()}
        wanted.update({str(binding_id): "off" for binding_id in created})
        for binding_id, mode in sorted(wanted.items()):
            if await self._restore_mode(ctx, binding_id, mode):
                changed = True
        return RollbackOutcome(
            target=target,
            status="rolled_back" if changed else "not_needed",
            version_after=version_after,
        )

    async def _created_ids(
        self,
        ctx: PlatformControlContext,
        snapshot: Mapping[str, Any],
        policy_id: str,
        prior_modes: Mapping[str, Any],
    ) -> list[str]:
        """The bindings this publish created, as recorded before it wrote."""
        recorded = snapshot.get("created_binding_ids")
        if recorded is None:
            # A snapshot from before the ids were recorded: every binding with no prior mode.
            current = await self._bindings.list(
                ctx.scope.customer_id, policy_id=policy_id, domain_ids=ctx.scope.allowed_domains
            )
            return sorted({b.binding.binding_id.root for b in current} - prior_modes.keys())
        if not isinstance(recorded, list) or not all(isinstance(i, str) for i in recorded):
            raise InvalidSchemaError("the snapshot is not usable", reason=ROLLBACK_TOKEN_INVALID)
        return [str(binding_id) for binding_id in recorded]

    async def _restore_mode(self, ctx: PlatformControlContext, binding_id: str, mode: str) -> bool:
        wanted = _MODES.get(mode)
        if wanted is None:
            raise InvalidSchemaError(
                "the token names an unknown mode", reason=ROLLBACK_TOKEN_INVALID
            )
        scope = ctx.scope
        current = await self._bindings.get(scope.customer_id, binding_id)
        if current is None or current.binding.domain_id.root not in scope.allowed_domains:
            return False
        now_mode = current.binding.mode.root if current.binding.mode else "audit"
        if now_mode == wanted:
            return False
        await self._bindings.set_mode(
            scope.customer_id,
            binding_id,
            wanted,
            if_match=current.etag,
            updated_by=principal_id(scope),
            intent_id=ctx.intent_id,
            audit_id=ctx.audit_id,
        )
        return True
