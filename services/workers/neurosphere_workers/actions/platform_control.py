"""The ``platform-control`` write connector: NeuroSphere's own governed state (PRP-108 item 3).

:class:`PlatformControlConnector` adapts the core handlers
(``neurosphere_core.actions.platform_control``) to the SDK ``WriteConnector`` calls the one
action executor makes, for the five governance kinds (``agent_version_approve``,
``agent_version_suspend``, ``capture_policy_change``, ``governance_policy_publish``,
``enforcement_mode_change``). The governed state IS the target ("NeuroSphere state change",
``effect: neurosphere_state``); nothing here stands in for an external change.

* ``dry_run`` plans through the handler (grammar, cloud boundary, scope, current version) and
  writes nothing; the result carries ``evidence`` with ``effect: neurosphere_state``. Handler
  refusals (``action_kind_mismatch``, ``stale_version``, ``point_cannot_enforce``,
  ``cloud_boundary_mismatch``, ...) propagate unchanged as the taxonomy errors the executor maps.
* ``apply`` and ``rollback`` write under the WORKER's own derived scope (``ScopeProvider``),
  which must hold ``catalog.curate`` in the intent's domain (never a bypass), and are audited
  ``before`` and ``after`` on the domain's chain (operations ``platform_control.apply`` and
  ``platform_control.rollback``). An audit record holds the intent id, the target id and its
  versions, a digest of the ids and kind, and the machine label ``effect=neurosphere_state``;
  never content.
* ``verify`` calls the handler's ``read_back``, which reads the STORE (never the apply result).

Ids. A ``WriteRequest`` carries no intent id, approval or approver, and ids are never trusted
from the diff. :class:`PlatformControlExecutor` (an ``ActionExecutor`` subclass, optionally
composed with APIM publication recording) loads the stored intent before each pass, resolves
the approval from the linked maker-checker review item and its effective decision, and binds
:class:`ExecutionIds` in a ``ContextVar`` for exactly that pass (reset in ``finally``). The
approval's durable id is the effective ``ApprovalDecision.decision_id`` (the decision log entry
is itself audited on the domain chain); ``decided_by`` is the reviewer's person canonical id.
``apply`` and ``rollback`` refuse ``intent_evidence_required`` when no ids are bound for the
request's target; ``dry_run`` and ``verify`` also work without them (the API's validation path)
and then infer the kind from the target type and diff grammar.

:func:`build_platform_control_target` assembles the connector from its stores;
``runtime.factories`` registers it unless ``NS_PLATFORM_CONTROL_ENABLED=false`` (the five kinds
are then advisory).
"""

from __future__ import annotations

import contextvars
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_connector import build_manifest
from neurosphere_connector.write import (
    ApplyResult,
    DryRunResult,
    OperationCheck,
    RollbackResult,
    VerifyResult,
    WriteRequest,
    WriteTargetRegistry,
)
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest, Granularity
from neurosphere_core.actions import ActionAuditor, ActionService, IntentKey, StoredIntent
from neurosphere_core.actions.errors import ActionValidationError
from neurosphere_core.actions.platform_control import (
    ACTION_KIND_MISMATCH,
    AGENT_VERSION_APPROVE_KIND,
    AGENT_VERSION_ENTITY_TYPE,
    AGENT_VERSION_SUSPEND_KIND,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    ROLLBACK_UNAVAILABLE,
    AgentVersionHandler,
    CapturePolicyChangeHandler,
    EnforcementModeChangeHandler,
    GovernancePolicyPublishHandler,
    PlatformControlContext,
    PlatformControlHandlers,
    PlatformControlRequest,
    PriorStateStore,
    parse_agent_version_approve_diff,
    parse_agent_version_suspend_diff,
)
from neurosphere_core.actions.targets import (
    PLATFORM_CONTROL_ACTION_KINDS,
    PLATFORM_CONTROL_CONNECTOR,
)
from neurosphere_core.audit import (
    AuditContext,
    AuditDraft,
    AuditRepository,
    build_after,
    build_before,
    make_subject,
    run_audited_mutation,
)
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    ValidationIssue,
)
from neurosphere_core.governance.policy import BindingStore, PolicyDefinitionStore, PolicyLifecycle
from neurosphere_core.governance.policy.exceptions import default_reviewer_resolver
from neurosphere_core.hitl import ImmutableDecision, ReviewItem
from neurosphere_core.interactions import CapturePolicyStore
from neurosphere_core.scope import IdentityScope
from pydantic import ConfigDict, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_workers.actions.apim import PublicationRecorder, PublicationRecordingExecutor
from neurosphere_workers.actions.executor import ActionExecutor, ExecutionReport
from neurosphere_workers.publication.recorder import ScopeProvider

__all__ = [
    "APPLY_OPERATION",
    "APPROVAL_UNRESOLVED",
    "EFFECT_LABEL",
    "ROLLBACK_OPERATION",
    "TARGET_DOMAIN_MISMATCH",
    "WORKER_SCOPE_DENIED",
    "WORKER_SCOPE_UNAVAILABLE",
    "ApprovalRecords",
    "ExecutionIds",
    "PlatformControlConnector",
    "PlatformControlDryRunResult",
    "PlatformControlExecutor",
    "PlatformControlPublicationExecutor",
    "PlatformControlSettings",
    "PlatformControlStores",
    "bound_execution",
    "build_platform_control_target",
    "compose_platform_control_executor",
    "load_platform_control_settings",
    "register_platform_control_target",
    "resolve_execution_ids",
]

logger = logging.getLogger("neurosphere.workers.actions")

#: The human label of every platform-control effect (UI, docs, manifest). Audit details are
#: machine codes only, so audit records carry :data:`_EFFECT_DETAIL` instead.
EFFECT_LABEL: Final = "NeuroSphere state change"
APPLY_OPERATION: Final = "platform_control.apply"
ROLLBACK_OPERATION: Final = "platform_control.rollback"
#: The worker's derived scope does not hold ``catalog.curate`` in the intent's domain.
WORKER_SCOPE_DENIED: Final = "worker_scope_denied"
#: The worker's derived scope could not be obtained (identity not configured or lookup failed).
WORKER_SCOPE_UNAVAILABLE: Final = "worker_scope_unavailable"
#: The handler's target lives in another domain than the intent.
TARGET_DOMAIN_MISMATCH: Final = "target_domain_mismatch"
#: The approval of a platform-control intent could not be read (retried on a later pass).
APPROVAL_UNRESOLVED: Final = "approval_unresolved"

_EFFECT_DETAIL: Final = f"effect={EFFECT_NEUROSPHERE_STATE}"
_CONNECTOR_VERSION: Final = "0.1.0"
_DRY_RUN_CORRELATION: Final = "platform-control-dry-run"
_REASON_CHARS: Final = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")
_UNVERIFIED_PATH: Final = "/"


def _utc_now() -> datetime:
    return datetime.now(UTC)


# -- the executed intent's ids, bound per executor pass ---------------------------------------


@dataclass(frozen=True, slots=True)
class ExecutionIds:
    """The executed intent's ids, from the STORED intent and its approval (never the diff).

    ``audit_id`` is the effective approval decision's id (a lowercase UUID, see the module
    docstring); ``decided_by`` the approver's person canonical id (``None`` when the reviewer is
    not a person). ``target_id`` binds the ids to exactly one target.
    """

    intent_id: str
    audit_id: str
    decided_by: str | None
    correlation_id: str
    customer_id: str
    domain_id: str
    action_kind: str
    target_id: str


_EXECUTION: Final[contextvars.ContextVar[ExecutionIds | None]] = contextvars.ContextVar(
    "neurosphere_platform_control_execution", default=None
)


def bound_execution() -> ExecutionIds | None:
    """The ids bound for the running executor pass, if any."""
    return _EXECUTION.get()


@runtime_checkable
class ApprovalRecords(Protocol):
    """The slice of ``HitlService`` the executor reads the approval from."""

    async def get(self, item_id: str) -> ReviewItem | None: ...

    async def decisions(self, item_id: str) -> Sequence[ImmutableDecision]: ...


def _person_id(item: ReviewItem, decision: ImmutableDecision) -> str | None:
    resolved = default_reviewer_resolver(item, decision)
    if resolved is None or resolved.split(":")[3:4] != ["person"]:
        return None
    return resolved


async def resolve_execution_ids(
    stored: StoredIntent, approvals: ApprovalRecords
) -> ExecutionIds | None:
    """The ids of an approved platform-control intent, or ``None`` when there is no approval
    bound to exactly this intent and confirmation (apply then refuses, nothing is written).

    Store failures propagate (the executor pass is deferred, never failed on an outage).
    """
    intent = stored.intent
    item_id = stored.review_item_id
    confirmation = intent.confirmation_hash
    if item_id is None or confirmation is None:
        return None
    item = await approvals.get(item_id)
    if (
        item is None
        or item.kind != "maker_checker"
        or item.intent_id != stored.intent_id
        or item.decision_id is None
    ):
        return None
    decision: ImmutableDecision | None = None
    for candidate in await approvals.decisions(item_id):
        if (
            isinstance(candidate, ImmutableDecision)
            and candidate.decision_id.root == item.decision_id
        ):
            decision = candidate
            break
    if (
        decision is None
        or decision.decision != "approved"
        or decision.intent_id is None
        or decision.intent_id.root != stored.intent_id
        or decision.approved_confirmation_hash is None
        or decision.approved_confirmation_hash.root != confirmation.root
    ):
        return None
    return ExecutionIds(
        intent_id=stored.intent_id,
        audit_id=decision.decision_id.root,
        decided_by=_person_id(item, decision),
        correlation_id=f"platform-control-{stored.intent_id[:8]}",
        customer_id=stored.customer_id,
        domain_id=stored.domain_id,
        action_kind=intent.action_kind,
        target_id=intent.target.canonical_id,
    )


class _ContextBinding:
    """Shared ``execute`` override: bind the ids, run the pass, always reset."""

    _pc_service: ActionService
    _pc_approvals: ApprovalRecords

    async def _bind_and_run(
        self, key: IntentKey, run: Callable[[IntentKey], Any]
    ) -> ExecutionReport:
        ids: ExecutionIds | None = None
        try:
            stored = await self._pc_service.get(key)
        except Exception:  # the pass itself reports a missing or unreadable intent
            stored = None
        if (
            stored is not None
            and stored.state == "executing"
            and stored.intent.action_kind in PLATFORM_CONTROL_ACTION_KINDS
        ):
            try:
                ids = await resolve_execution_ids(stored, self._pc_approvals)
            except Exception as exc:
                reason = exc.reason if isinstance(exc, NeuroSphereError) else None
                logger.warning(
                    "platform-control approval lookup failed; deferring",
                    extra={
                        "event": "action.platform_control_approval_unresolved",
                        "intent_id": key.intent_id,
                        "reason": reason if isinstance(reason, str) else APPROVAL_UNRESOLVED,
                    },
                )
                return ExecutionReport(key.intent_id, "deferred", APPROVAL_UNRESOLVED, stored.state)
        token = _EXECUTION.set(ids)
        try:
            report: ExecutionReport = await run(key)
            return report
        finally:
            _EXECUTION.reset(token)


def _check_approvals(approvals: object) -> ApprovalRecords:
    if not isinstance(approvals, ApprovalRecords):
        raise TypeError("approvals must provide get(item_id) and decisions(item_id)")
    return approvals


class PlatformControlExecutor(_ContextBinding, ActionExecutor):
    """``ActionExecutor`` that binds :class:`ExecutionIds` around each pass (module docstring)."""

    def __init__(
        self,
        service: ActionService,
        registry: WriteTargetRegistry,
        *,
        approvals: ApprovalRecords,
        **options: Any,
    ) -> None:
        super().__init__(service, registry, **options)
        self._pc_service = service
        self._pc_approvals = _check_approvals(approvals)

    async def execute(self, key: IntentKey) -> ExecutionReport:
        return await self._bind_and_run(key, super().execute)


class PlatformControlPublicationExecutor(_ContextBinding, PublicationRecordingExecutor):
    """Both behaviours: ids bound for platform-control intents AND the APIM publication hand-off
    after a succeeded Grant/McpServer publication (``PublicationRecordingExecutor``)."""

    def __init__(
        self,
        service: ActionService,
        registry: WriteTargetRegistry,
        *,
        approvals: ApprovalRecords,
        recorder: PublicationRecorder,
        auditor: ActionAuditor,
        **options: Any,
    ) -> None:
        super().__init__(service, registry, recorder=recorder, auditor=auditor, **options)
        self._pc_service = service
        self._pc_approvals = _check_approvals(approvals)

    async def execute(self, key: IntentKey) -> ExecutionReport:
        return await self._bind_and_run(key, super().execute)


def compose_platform_control_executor(
    service: ActionService,
    registry: WriteTargetRegistry,
    *,
    approvals: ApprovalRecords,
    auditor: ActionAuditor,
    recorder: PublicationRecorder | None,
    **options: Any,
) -> ActionExecutor:
    """The id-binding executor; with a ``recorder`` it also records APIM publications."""
    if recorder is None:
        return PlatformControlExecutor(service, registry, approvals=approvals, **options)
    return PlatformControlPublicationExecutor(
        service, registry, approvals=approvals, recorder=recorder, auditor=auditor, **options
    )


# -- the connector ------------------------------------------------------------------------------


EvidenceValue = str | int | bool | None


class PlatformControlDryRunResult(DryRunResult):
    """``DryRunResult`` plus the plan's ``evidence`` (ids, versions, reason codes, the effect)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: dict[str, EvidenceValue] = Field(default_factory=dict)


def _reason_code(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None) if isinstance(exc, NeuroSphereError) else None
    if not isinstance(reason, str) or not reason:
        reason = exc.code if isinstance(exc, NeuroSphereError) else "error"
    cleaned = "".join(c for c in reason.lower() if c in _REASON_CHARS)[:64]
    return cleaned if cleaned and cleaned[0].isalpha() else "error"


def _evidence_required() -> InvalidSchemaError:
    return InvalidSchemaError(
        "applying a platform-control change needs the executed intent's ids",
        errors=[ValidationIssue("/intent_id", "required")],
        reason=EVIDENCE_REQUIRED,
    )


class PlatformControlConnector:
    """``WriteConnector`` over :class:`PlatformControlHandlers` (see the module docstring)."""

    def __init__(
        self,
        handlers: PlatformControlHandlers,
        *,
        audit: AuditRepository,
        scopes: ScopeProvider,
        deployment_cloud: str,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if deployment_cloud not in ("commercial", "government"):
            raise ValueError("deployment cloud must be commercial or government")
        kinds = handlers.action_kinds
        if not kinds or not kinds <= PLATFORM_CONTROL_ACTION_KINDS:
            raise ValueError("handlers must serve platform-control action kinds only")
        if not isinstance(audit, AuditRepository):
            raise TypeError("an audit repository is required: apply and rollback are audited")
        self._handlers = handlers
        self._audit = audit
        self._scopes = scopes
        self._cloud = deployment_cloud
        self._clock = clock
        self._manifest = build_manifest(
            name=PLATFORM_CONTROL_CONNECTOR,
            version=_CONNECTOR_VERSION,
            capabilities=[],
            supported_clouds=["commercial", "government"],
            granularity=Granularity(time_grain="event", subject_level="tenant"),
            write_actions=sorted(kinds),  # type: ignore[arg-type]
        )

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    @property
    def advisory(self) -> bool:
        return False

    @property
    def deployment_cloud(self) -> str:
        return self._cloud

    # -- helpers ---------------------------------------------------------------------------

    def _bound(self, request_target_id: str) -> ExecutionIds | None:
        ids = _EXECUTION.get()
        if ids is None or ids.target_id != request_target_id:
            return None
        return ids

    def _kind(self, request: WriteRequest, ids: ExecutionIds | None) -> str:
        if ids is not None:
            return ids.action_kind
        entity_type = request.target.entity_type
        if entity_type == AGENT_VERSION_ENTITY_TYPE:
            for kind, parse in (
                (AGENT_VERSION_APPROVE_KIND, parse_agent_version_approve_diff),
                (AGENT_VERSION_SUSPEND_KIND, parse_agent_version_suspend_diff),
            ):
                try:
                    parse(request.proposed_diff)
                except InvalidSchemaError:
                    continue
                return kind
            raise ActionValidationError(
                ACTION_KIND_MISMATCH, "the diff is not an agent version approve or suspend diff"
            )
        kinds = sorted(
            kind
            for kind in self._handlers.action_kinds
            if entity_type in getattr(self._handlers.get(kind), "entity_types", frozenset())
        )
        if len(kinds) != 1:
            raise ActionValidationError(
                ACTION_KIND_MISMATCH, "no platform-control handler serves this target"
            )
        return kinds[0]

    async def _scope(self) -> IdentityScope:
        try:
            return await self._scopes.get()
        except NeuroSphereError:
            raise
        except Exception:
            raise DependencyTransientError(
                "the worker's derived scope is unavailable", reason=WORKER_SCOPE_UNAVAILABLE
            ) from None

    async def _context(self, ids: ExecutionIds | None) -> PlatformControlContext:
        scope = await self._scope()
        if ids is None:
            return PlatformControlContext(scope=scope, correlation_id=_DRY_RUN_CORRELATION)
        return PlatformControlContext(
            scope=scope,
            correlation_id=ids.correlation_id,
            intent_id=ids.intent_id,
            audit_id=ids.audit_id,
            decided_by=ids.decided_by,
        )

    def _require_curate(self, scope: IdentityScope, ids: ExecutionIds) -> None:
        if scope.customer_id != ids.customer_id or ids.domain_id not in domains_with_permission(
            scope, Permission.CATALOG_CURATE, now=self._clock()
        ):
            raise ForbiddenError(
                "the worker identity may not change state in this domain",
                reason=WORKER_SCOPE_DENIED,
            )

    @staticmethod
    def _request(kind: str, request: WriteRequest) -> PlatformControlRequest:
        return PlatformControlRequest(
            action_kind=kind,
            target=request.target,
            target_version=request.target_version,
            proposed_diff=request.proposed_diff,
        )

    def _audit_context(
        self, scope: IdentityScope, ids: ExecutionIds, operation: str
    ) -> AuditContext:
        return AuditContext.from_scope(
            scope,
            correlation_id=ids.correlation_id,
            operation=operation,
            channel="worker",
            intent_id=ids.intent_id,
        )

    @staticmethod
    def _digest(ids: ExecutionIds, **versions: str | None) -> str:
        """Ids, kind and versions only (never content), hashed into the subject digest."""
        return sha256_digest(
            {
                "effect": EFFECT_NEUROSPHERE_STATE,
                "action_kind": ids.action_kind,
                "intent_id": ids.intent_id,
                "approval_id": ids.audit_id,
                **versions,
            }
        )

    # -- WriteConnector calls --------------------------------------------------------------

    async def dry_run(self, request: WriteRequest) -> PlatformControlDryRunResult:
        ids = self._bound(request.target.canonical_id)
        kind = self._kind(request, ids)
        handler = self._handlers.require(kind, request.target.entity_type)
        ctx = await self._context(ids)
        planned = await handler.plan(ctx, self._request(kind, request))
        evidence: dict[str, EvidenceValue] = dict(planned.evidence)
        evidence["effect"] = EFFECT_NEUROSPHERE_STATE
        evidence["effect_label"] = EFFECT_LABEL
        evidence["action_kind"] = kind
        return PlatformControlDryRunResult(
            target=planned.target,
            target_version=planned.target_version,
            planned_diff=planned.planned_diff,
            would_change=planned.would_change,
            evidence=evidence,
        )

    async def apply(self, request: WriteRequest) -> ApplyResult:
        ids = self._bound(request.target.canonical_id)
        if ids is None:
            raise _evidence_required()
        kind = ids.action_kind
        handler = self._handlers.require(kind, request.target.entity_type)
        ctx = await self._context(ids)
        self._require_curate(ctx.scope, ids)
        pc_request = self._request(kind, request)
        planned = await handler.plan(ctx, pc_request)
        domain = planned.evidence.get("domain_id")
        if domain is not None and domain != ids.domain_id:
            raise ForbiddenError(
                "the target lives in another domain than the intent",
                reason=TARGET_DOMAIN_MISMATCH,
            )
        audit_ctx = self._audit_context(ctx.scope, ids, APPLY_OPERATION)
        target = request.target
        before = make_subject(
            target.canonical_id,
            target.entity_type,
            target_version=request.target_version,
            state_digest=self._digest(ids, version_before=request.target_version),
        )

        async def mutate() -> ApplyResult:
            applied = await handler.apply(ctx, pc_request)
            return ApplyResult(
                target=applied.target,
                version_before=applied.version_before,
                version_after=applied.version_after,
                applied_diff=applied.applied_diff,
                rollback_token=applied.rollback_token,
            )

        def succeeded(result: ApplyResult) -> AuditDraft:
            subject = make_subject(
                target.canonical_id,
                target.entity_type,
                target_version=result.version_after,
                state_digest=self._digest(
                    ids, version_before=result.version_before, version_after=result.version_after
                ),
            )
            # Not verified here: the executor's verify reads the store back afterwards.
            return build_after(
                audit_ctx,
                subject,
                result="succeeded",
                verified=False,
                detail=f"{_EFFECT_DETAIL}.kind={kind}",
            )

        def failed(exc: BaseException) -> AuditDraft:
            return build_after(
                audit_ctx,
                before,
                result="failed",
                verified=False,
                detail=f"{_EFFECT_DETAIL}.refused={_reason_code(exc)}",
            )

        return await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(ids.customer_id, ids.domain_id),
            before=build_before(audit_ctx, before),
            mutate=mutate,
            after=succeeded,
            on_error=failed,
        )

    async def verify(self, request: WriteRequest) -> VerifyResult:
        ids = self._bound(request.target.canonical_id)
        kind = self._kind(request, ids)
        handler = self._handlers.require(kind, request.target.entity_type)
        ctx = await self._context(ids)
        observed = await handler.read_back(ctx, self._request(kind, request))
        checks = tuple(
            OperationCheck(op=c.op, path=c.path, matched=c.matched, observed=c.observed)
            for c in observed.checks
        )
        if not checks:  # nothing compared is never a match
            checks = (
                OperationCheck(
                    op="test",
                    path=_UNVERIFIED_PATH,
                    matched=False,
                    verifiable=False,
                    reason="no_read_back_checks",
                ),
            )
        return VerifyResult(
            target=request.target,
            requested_diff=request.proposed_diff,
            observed_state=dict(observed.observed_state),
            observed_version=observed.observed_version,
            checks=checks,
        )

    async def rollback(self, applied: ApplyResult) -> RollbackResult:
        target = applied.target
        ids = self._bound(target.canonical_id)
        if ids is None:
            raise _evidence_required()
        if applied.rollback_token is None:
            raise CapabilityUnavailableError(
                ROLLBACK_UNAVAILABLE, "the applied change left no rollback token"
            )
        token = applied.rollback_token
        handler = self._handlers.require(ids.action_kind, target.entity_type)
        ctx = await self._context(ids)
        self._require_curate(ctx.scope, ids)
        audit_ctx = self._audit_context(ctx.scope, ids, ROLLBACK_OPERATION)
        before = make_subject(
            target.canonical_id,
            target.entity_type,
            target_version=applied.version_after,
            state_digest=self._digest(ids, version_after=applied.version_after),
        )

        async def mutate() -> RollbackResult:
            outcome = await handler.rollback(ctx, target, token)
            return RollbackResult(
                target=outcome.target, status=outcome.status, version_after=outcome.version_after
            )

        def succeeded(result: RollbackResult) -> AuditDraft:
            subject = make_subject(
                target.canonical_id,
                target.entity_type,
                target_version=result.version_after,
                state_digest=self._digest(
                    ids, version_after=applied.version_after, restored=result.version_after
                ),
            )
            return build_after(
                audit_ctx,
                subject,
                result="rolled_back" if result.status == "rolled_back" else "succeeded",
                verified=False,
                detail=f"{_EFFECT_DETAIL}.kind={ids.action_kind}.rollback={result.status}",
            )

        def failed(exc: BaseException) -> AuditDraft:
            return build_after(
                audit_ctx,
                before,
                result="failed",
                verified=False,
                detail=f"{_EFFECT_DETAIL}.refused={_reason_code(exc)}",
            )

        return await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(ids.customer_id, ids.domain_id),
            before=build_before(audit_ctx, before),
            mutate=mutate,
            after=succeeded,
            on_error=failed,
        )


# -- composition --------------------------------------------------------------------------------


def build_platform_control_target(
    *,
    policies: PolicyDefinitionStore,
    bindings: BindingStore,
    lifecycle: PolicyLifecycle,
    capture_policies: CapturePolicyStore,
    catalog: CatalogRepository,
    snapshots: PriorStateStore,
    audit: AuditRepository,
    scopes: ScopeProvider,
    deployment_cloud: str,
    clock: Callable[[], datetime] = _utc_now,
) -> PlatformControlConnector:
    """The connector with all five handlers over the given stores (no I/O happens here).

    PRP-105 definition and binding stores plus ``PolicyLifecycle`` (``governance_policy_publish``,
    ``enforcement_mode_change``), PRP-103's capture policy store (``capture_policy_change``), the
    catalog repository (``agent_version_*``), the prior-state snapshot store, the audit
    repository (apply/rollback records and the capture change's own audit) and the worker's
    ``ScopeProvider``. ``deployment_cloud`` is the deployment's cloud; a target in another cloud
    is refused ``cloud_boundary_mismatch``.
    """
    handlers = PlatformControlHandlers(
        [
            GovernancePolicyPublishHandler(
                policies=policies,
                bindings=bindings,
                lifecycle=lifecycle,
                catalog=catalog,
                snapshots=snapshots,
                deployment_cloud=deployment_cloud,
                clock=clock,
            ),
            EnforcementModeChangeHandler(
                bindings=bindings, deployment_cloud=deployment_cloud, clock=clock
            ),
            CapturePolicyChangeHandler(
                store=capture_policies,
                audit=audit,
                snapshots=snapshots,
                deployment_cloud=deployment_cloud,
                clock=clock,
            ),
            AgentVersionHandler(
                catalog=catalog,
                snapshots=snapshots,
                deployment_cloud=deployment_cloud,
                clock=clock,
            ),
        ]
    )
    return PlatformControlConnector(
        handlers, audit=audit, scopes=scopes, deployment_cloud=deployment_cloud, clock=clock
    )


class PlatformControlSettings(BaseSettings):
    """``NS_PLATFORM_CONTROL_ENABLED`` (PRP-108): ON by default; ``false`` leaves the five
    governance kinds advisory (drafts stay visible, nothing executes). No value here is secret."""

    model_config = SettingsConfigDict(
        env_prefix="NS_PLATFORM_CONTROL_", frozen=True, extra="ignore"
    )

    enabled: bool = True


def load_platform_control_settings() -> PlatformControlSettings:
    """``NS_PLATFORM_CONTROL_*``; a malformed value raises ``ValueError``."""
    try:
        return PlatformControlSettings()
    except ValidationError:
        raise ValueError("platform-control settings are invalid") from None


@dataclass(frozen=True, slots=True)
class PlatformControlStores:
    """Everything :func:`build_platform_control_target` needs; the worker and the API each
    build their own (Cosmos outside tests) and pass it to ``register_write_targets``."""

    policies: PolicyDefinitionStore
    bindings: BindingStore
    lifecycle: PolicyLifecycle
    capture_policies: CapturePolicyStore
    catalog: CatalogRepository
    snapshots: PriorStateStore
    audit: AuditRepository
    scopes: ScopeProvider
    deployment_cloud: str

    def build(self) -> PlatformControlConnector:
        return build_platform_control_target(
            policies=self.policies,
            bindings=self.bindings,
            lifecycle=self.lifecycle,
            capture_policies=self.capture_policies,
            catalog=self.catalog,
            snapshots=self.snapshots,
            audit=self.audit,
            scopes=self.scopes,
            deployment_cloud=self.deployment_cloud,
        )


def register_platform_control_target(
    registry: WriteTargetRegistry,
    stores: PlatformControlStores | None,
    *,
    settings: PlatformControlSettings | None = None,
) -> bool:
    """Register the connector unless disabled; True when registered.

    ``NS_PLATFORM_CONTROL_ENABLED=false`` (or no ``stores``) registers nothing, so the five
    kinds stay advisory. Never registers twice. A connector that cannot be built is skipped with
    a logged reason (fail closed: the kinds stay advisory).
    """
    config = settings if settings is not None else load_platform_control_settings()
    if not config.enabled:
        return False
    if stores is None:
        _skipped("platform_control_stores_unconfigured")
        return False
    if registry.holds(PLATFORM_CONTROL_CONNECTOR):
        _skipped("write_target_duplicate")
        return False
    try:
        registry.register(stores.build())
    except (CapabilityUnavailableError, ValueError, TypeError) as exc:
        reason = exc.reason if isinstance(exc, CapabilityUnavailableError) else None
        _skipped(reason if isinstance(reason, str) and reason else "platform_control_invalid")
        return False
    logger.info(
        "write target registered: %s",
        PLATFORM_CONTROL_CONNECTOR,
        extra={
            "event": "write_target.registered",
            "target": "platform_control",
            "connector": PLATFORM_CONTROL_CONNECTOR,
        },
    )
    return True


def _skipped(reason: str) -> None:
    logger.warning(
        "write target not registered: platform_control (%s)",
        reason,
        extra={"event": "write_target.skipped", "target": "platform_control", "reason": reason},
    )
