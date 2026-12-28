"""The ``platform-control`` write connector: NeuroSphere's own governed state (PRP-108 item 3).

:class:`PlatformControlConnector` adapts the core handlers
(``neurosphere_core.actions.platform_control``) to the SDK ``WriteConnector`` calls the one
action executor makes, for the five governance kinds (``agent_version_approve``,
``agent_version_suspend``, ``capture_policy_change``, ``governance_policy_publish``,
``enforcement_mode_change``). The governed state IS the target ("NeuroSphere state change",
``effect: neurosphere_state``); nothing here stands in for an external change.

* ``dry_run`` plans through the handler (grammar, cloud boundary, scope, current version) and
  writes nothing; the result carries ``evidence`` with ``effect: neurosphere_state``. It also
  refuses ``worker_scope_denied`` when the worker's scope lacks ``catalog.curate`` in the target's
  domain, so a proposal the worker could never apply fails at validation, not at apply. Handler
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
approval's id is the ``audit_id`` of the audit record the decision log wrote for the effective
decision (found on the domain's chain by operation, intent and decision digest, so it is the same
after a restart); an approval without that record is no approval. ``decided_by`` is the reviewer's
person canonical id.
``apply`` and ``rollback`` refuse ``intent_evidence_required`` when no ids are bound for the
request's target; ``dry_run`` and ``verify`` also work without them (the API's validation path)
and then infer the kind from the target type and diff grammar.

Fix resolution (PRP-109 D3). When an ``agent_version_suspend`` pass ends ``succeeded`` with the
stored execution's ``verify_matched`` True, the executor hands the stored intent to the
connector's :class:`ViolationFixResolver`: every ``policy_violation`` named in the intent's
``evidence`` is resolved with ``resolution.intent_id`` = the intent (``fix_verified``) and an
audited ``govpolicy.violation_resolve`` (``before`` + ``after`` on ``<customer>.governance-policy``,
the same subject shape the evaluator writes). It runs AFTER the pass reported its outcome, so it
can never change the action's result: the suspension stands. A violation it cannot resolve
(outage, ETag churn, scope refusal) is logged, audited ``failed`` and counted
(``ns.platform_control.fix_resolve``), and left to the evaluator's ``resolve_missing`` (which
resolves it ``condition_cleared`` without an intent id once the rule window no longer sees it).
No resolver is wired when the stores carry no violation store (the API's validation-only copy).

:func:`build_platform_control_target` assembles the connector from its stores;
``runtime.factories`` registers it unless ``NS_PLATFORM_CONTROL_ENABLED=false`` (the five kinds
are then advisory).
"""

from __future__ import annotations

import contextvars
import logging
from collections.abc import Awaitable, Callable, Sequence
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
    TARGET_DOMAIN_MISMATCH,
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
    target_domain_mismatch,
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
from neurosphere_core.governance.policy import (
    BindingStore,
    PolicyDefinitionStore,
    PolicyLifecycle,
    ViolationStore,
    governance_policy_chain_id,
    violation_canonical_id,
)
from neurosphere_core.governance.policy.evaluate import OPERATION_VIOLATION_RESOLVE
from neurosphere_core.governance.policy.exceptions import default_reviewer_resolver
from neurosphere_core.governance.policy.ids import POLICY_VIOLATION_ENTITY_TYPE
from neurosphere_core.governance.policy.store import FixResolution, StoredViolation
from neurosphere_core.hitl import ImmutableDecision, ReviewItem
from neurosphere_core.interactions import CapturePolicyStore
from neurosphere_core.scope import IdentityScope
from opentelemetry import metrics as otel_metrics
from opentelemetry.metrics import Meter
from pydantic import ConfigDict, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_workers.actions.apim import PublicationRecorder, PublicationRecordingExecutor
from neurosphere_workers.actions.executor import ActionExecutor, ExecutionReport
from neurosphere_workers.publication.recorder import ScopeProvider

__all__ = [
    "APPLY_OPERATION",
    "APPROVAL_UNRESOLVED",
    "EFFECT_LABEL",
    "FIX_RESOLVE_METRIC",
    "ROLLBACK_OPERATION",
    "TARGET_DOMAIN_MISMATCH",
    "WORKER_SCOPE_DENIED",
    "WORKER_SCOPE_UNAVAILABLE",
    "ApprovalRecords",
    "ExecutionIds",
    "FixReport",
    "PlatformControlConnector",
    "PlatformControlDryRunResult",
    "PlatformControlExecutor",
    "PlatformControlPublicationExecutor",
    "PlatformControlSettings",
    "PlatformControlStores",
    "ViolationFixResolver",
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
#: The approval of a platform-control intent could not be read (an outage is retried within the
#: executor's budget, a refusal fails the intent).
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

    ``audit_id`` is the approval's audit record (a lowercase UUID, see the module docstring);
    ``decided_by`` the approver's person canonical id (``None`` when the reviewer is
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

    async def decision_audit_id(self, item: ReviewItem, decision: ImmutableDecision) -> str | None:
        """The audit record written for ``decision``; ``None`` when there is none."""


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

    Store failures propagate: the executor retries an outage within its retry budget and fails
    the intent when the lookup is refused. Nothing is applied either way.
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
    audit_id = await approvals.decision_audit_id(item, decision)
    if audit_id is None:
        logger.error(
            "approval has no audit record; nothing is applied",
            extra={
                "event": "action.platform_control_approval_unaudited",
                "intent_id": stored.intent_id,
            },
        )
        return None
    return ExecutionIds(
        intent_id=stored.intent_id,
        audit_id=audit_id,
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
    _pc_registry: WriteTargetRegistry

    async def _bind_and_run(
        self,
        key: IntentKey,
        run: Callable[[IntentKey], Awaitable[ExecutionReport]],
        stop: Callable[[IntentKey, Exception, str], Awaitable[ExecutionReport]],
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
                    "platform-control approval lookup failed; nothing is applied",
                    extra={
                        "event": "action.platform_control_approval_unresolved",
                        "intent_id": key.intent_id,
                        "reason": reason if isinstance(reason, str) else APPROVAL_UNRESOLVED,
                    },
                )
                return await stop(key, exc, APPROVAL_UNRESOLVED)
        token = _EXECUTION.set(ids)
        try:
            report = await run(key)
        finally:
            _EXECUTION.reset(token)
        if (
            ids is not None
            and ids.action_kind == AGENT_VERSION_SUSPEND_KIND
            and report.outcome == "succeeded"
        ):
            await self._resolve_fixed(key)
        return report

    async def _resolve_fixed(self, key: IntentKey) -> None:
        """After a succeeded suspend pass: resolve the violations its evidence names (module
        docstring). Never raises and never changes the pass's report."""
        resolver = self._fix_resolver()
        if resolver is None:
            return
        try:
            stored = await self._pc_service.get(key)
            await resolver.resolve(stored)
        except Exception as exc:
            resolver.count("failed", _reason_code(exc))
            logger.warning(
                "violation fix resolve failed (reason=%s, error=%s); evaluator decides",
                _reason_code(exc),
                type(exc).__name__,
                extra={
                    "event": "action.platform_control_fix_resolve_failed",
                    "intent_id": key.intent_id,
                    "reason": _reason_code(exc),
                },
            )

    def _fix_resolver(self) -> ViolationFixResolver | None:
        try:
            connector = self._pc_registry.get(PLATFORM_CONTROL_CONNECTOR)
        except Exception:
            return None
        resolver = getattr(connector, "fix_resolver", None)
        return resolver if isinstance(resolver, ViolationFixResolver) else None


def _check_approvals(approvals: object) -> ApprovalRecords:
    if not isinstance(approvals, ApprovalRecords):
        raise TypeError("approvals must provide get, decisions and decision_audit_id")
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
        self._pc_registry = registry

    async def execute(self, key: IntentKey) -> ExecutionReport:
        return await self._bind_and_run(key, super().execute, self._stop_before_pass)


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
        self._pc_registry = registry

    async def execute(self, key: IntentKey) -> ExecutionReport:
        return await self._bind_and_run(key, super().execute, self._stop_before_pass)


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


# -- fix resolution (PRP-109 D3) ----------------------------------------------------------------

#: Counter of per-violation fix resolutions, attribute ``outcome`` (``resolved``,
#: ``already_resolved``, ``refused``, ``failed``) and ``reason`` (a machine code).
FIX_RESOLVE_METRIC: Final = "ns.platform_control.fix_resolve"
_METER_NAME: Final = "neurosphere_workers.actions"
_VIOLATION_PATH: Final = ("neurosphere", POLICY_VIOLATION_ENTITY_TYPE)
_FIX_REFUSED: Final = "evidence_out_of_scope"


@dataclass(frozen=True, slots=True)
class FixReport:
    """What :meth:`ViolationFixResolver.resolve` did, by violation id (ids only)."""

    resolved: tuple[str, ...] = ()
    already_resolved: tuple[str, ...] = ()
    refused: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    skipped: str | None = None


class ViolationFixResolver:
    """Resolves the violations a verified ``agent_version_suspend`` fixed (module docstring).

    Every id is re-checked here, never trusted from the draft: the evidence must be a
    ``<cloud>:<customer>:neurosphere:policy_violation:<id>`` of the deployment's cloud and the
    intent's customer, and the store reads it from the intent's own (customer, domain)
    partition and re-checks its cloud, customer and domain. The worker's derived scope must hold
    ``catalog.curate`` in the intent's domain (the permission it just applied the suspension
    under). Audit records carry ids, the status and a state digest; never content.
    """

    def __init__(
        self,
        violations: ViolationStore,
        *,
        audit: AuditRepository,
        scopes: ScopeProvider,
        deployment_cloud: str,
        clock: Callable[[], datetime] = _utc_now,
        meter: Meter | None = None,
    ) -> None:
        if not isinstance(violations, ViolationStore):
            raise TypeError("violations must be a ViolationStore")
        self._violations = violations
        self._audit = audit
        self._scopes = scopes
        self._cloud = deployment_cloud
        self._clock = clock
        self._counter: Any = (meter or otel_metrics.get_meter(_METER_NAME)).create_counter(
            FIX_RESOLVE_METRIC, unit="{violation}"
        )

    def count(self, outcome: str, reason: str) -> None:
        try:
            self._counter.add(1, {"outcome": outcome, "reason": reason})
        except Exception:  # a metrics failure never affects the resolution
            logger.debug("fix resolve counter failed", exc_info=True)

    def _violation_ids(self, stored: StoredIntent) -> tuple[list[str], list[str]]:
        """(in-scope violation ids, refused evidence refs) from the intent's evidence."""
        wanted: list[str] = []
        refused: list[str] = []
        for evidence in stored.intent.evidence:
            parts = evidence.ref.split(":", 4)
            if len(parts) != 5 or tuple(parts[2:4]) != _VIOLATION_PATH:
                continue  # not a violation reference (e.g. a catalog entity)
            if parts[:2] != [self._cloud, stored.customer_id] or not parts[4]:
                refused.append(evidence.ref)
                continue
            if parts[4] not in wanted:
                wanted.append(parts[4])
        return wanted, refused

    @staticmethod
    def _eligible(stored: StoredIntent) -> str | None:
        """``None`` when the intent is a succeeded, verified, not rolled back suspend."""
        record = stored.execution
        if stored.intent.action_kind != AGENT_VERSION_SUSPEND_KIND:
            return "not_a_suspend"
        if stored.state != "succeeded":
            return "not_succeeded"
        if record is None or record.verify_matched is not True or record.rolled_back:
            return "not_verified"
        return None

    async def resolve(self, stored: StoredIntent) -> FixReport:
        """Resolve every in-scope violation the intent's evidence names. Per-violation failures
        are audited, counted and reported; only an unusable worker scope raises."""
        skipped = self._eligible(stored)
        if skipped is not None:
            return FixReport(skipped=skipped)
        wanted, refused = self._violation_ids(stored)
        for _ in refused:
            self.count("refused", _FIX_REFUSED)
            logger.warning(
                "violation fix evidence outside the intent's scope; not resolved",
                extra={
                    "event": "action.platform_control_fix_refused",
                    "intent_id": stored.intent_id,
                    "reason": _FIX_REFUSED,
                },
            )
        if not wanted:
            return FixReport(refused=tuple(refused))
        scope = await self._scopes.get()
        if scope.customer_id != stored.customer_id or stored.domain_id not in (
            domains_with_permission(scope, Permission.CATALOG_CURATE, now=self._clock())
        ):
            for _ in wanted:
                self.count("refused", WORKER_SCOPE_DENIED)
            return FixReport(refused=(*refused, *wanted))
        ctx = AuditContext.from_scope(
            scope,
            correlation_id=f"platform-control-{stored.intent_id[:8]}",
            operation=OPERATION_VIOLATION_RESOLVE,
            channel="worker",
            intent_id=stored.intent_id,
        )
        done: dict[str, list[str]] = {"resolved": [], "already_resolved": [], "failed": []}
        for violation_id in wanted:
            outcome = await self._one(ctx, stored, violation_id)
            if outcome == "refused":
                refused.append(violation_id)
            else:
                done[outcome].append(violation_id)
        return FixReport(
            resolved=tuple(done["resolved"]),
            already_resolved=tuple(done["already_resolved"]),
            refused=tuple(refused),
            failed=tuple(done["failed"]),
        )

    def _subject(self, stored: StoredViolation) -> Any:
        violation = stored.violation
        return make_subject(
            violation_canonical_id(
                violation.cloud.root, violation.customer_id.root, violation.violation_id.root
            ),
            POLICY_VIOLATION_ENTITY_TYPE,
            state={
                "status": violation.status,
                "dedup_key": violation.dedup_key,
                "policy_id": violation.policy_id.root,
                "policy_version": violation.policy_version,
                "rule_id": violation.rule_id.root,
            },
        )

    async def _one(self, ctx: AuditContext, stored: StoredIntent, violation_id: str) -> str:
        """One violation: ``resolved``, ``already_resolved``, ``refused`` or ``failed``."""
        customer, domain = stored.customer_id, stored.domain_id
        chain = governance_policy_chain_id(customer)
        try:
            current = await self._violations.get(customer, domain, violation_id)
        except Exception as exc:
            return self._failed(stored, "read", exc)
        if current is None or current.violation.cloud.root != self._cloud:
            self.count("refused", _FIX_REFUSED)
            return "refused"
        if current.violation.status not in ("open", "excepted"):
            self.count("already_resolved", "no_change")
            return "already_resolved"
        before_subject = self._subject(current)
        try:
            before = await self._audit.append(chain, build_before(ctx, before_subject))
        except Exception as exc:
            return self._failed(stored, "audit", exc)
        try:
            result: FixResolution = await self._violations.resolve_fixed(
                cloud=self._cloud,
                customer_id=customer,
                domain_id=domain,
                violation_id=violation_id,
                intent_id=stored.intent_id,
                audit_id=str(before.audit_id.root),
                now=self._clock(),
            )
        except Exception as exc:
            await self._append_quietly(
                chain,
                build_after(
                    ctx,
                    before_subject,
                    result="failed",
                    verified=False,
                    detail=f"refused={_reason_code(exc)}",
                ),
            )
            return self._failed(stored, "store", exc)
        if result.outcome in ("not_found", "out_of_scope") or result.stored is None:
            await self._append_quietly(
                chain,
                build_after(
                    ctx, before_subject, result="failed", verified=False, detail=_FIX_REFUSED
                ),
            )
            self.count("refused", _FIX_REFUSED)
            return "refused"
        status = result.stored.violation.status
        detail = f"status={status}.reason=fix_verified"
        if result.outcome == "already_resolved":
            detail = f"status={status}.no_change"
        elif result.was_excepted:
            detail += ".was_excepted"
        await self._append_quietly(
            chain,
            build_after(
                ctx, self._subject(result.stored), result="succeeded", verified=True, detail=detail
            ),
        )
        self.count(result.outcome, "fix_verified")
        return result.outcome

    async def _append_quietly(self, chain: str, draft: AuditDraft) -> None:
        try:
            await self._audit.append(chain, draft)
        except Exception as exc:
            self.count("failed", "audit_after")
            logger.warning(
                "violation fix audit record failed (reason=%s, error=%s)",
                _reason_code(exc),
                type(exc).__name__,
                extra={
                    "event": "action.platform_control_fix_audit_failed",
                    "reason": _reason_code(exc),
                },
            )

    def _failed(self, stored: StoredIntent, step: str, exc: BaseException) -> str:
        self.count("failed", _reason_code(exc))
        logger.warning(
            "violation fix resolve failed at step %s (reason=%s, error=%s); evaluator decides",
            step,
            _reason_code(exc),
            type(exc).__name__,
            extra={
                "event": "action.platform_control_fix_resolve_failed",
                "intent_id": stored.intent_id,
                "step": step,
                "reason": _reason_code(exc),
            },
        )
        return "failed"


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
        fix_resolver: ViolationFixResolver | None = None,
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
        self._fix_resolver = fix_resolver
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

    @property
    def fix_resolver(self) -> ViolationFixResolver | None:
        """Resolves the violations a verified suspend fixed; ``None`` without a violation store."""
        return self._fix_resolver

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
            domain_id=ids.domain_id,
        )

    def _require_curate(self, scope: IdentityScope, customer_id: str, domain_id: object) -> None:
        if scope.customer_id != customer_id or domain_id not in domains_with_permission(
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
        if ids is not None:
            self._require_curate(ctx.scope, ids.customer_id, ids.domain_id)
        planned = await handler.plan(ctx, self._request(kind, request))
        domain = planned.evidence.get("domain_id")
        if ids is None:
            # The API's validation path knows no intent: the plan names the target's domain.
            self._require_curate(ctx.scope, ctx.scope.customer_id, domain)
        elif domain is not None and domain != ids.domain_id:
            raise target_domain_mismatch()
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
        self._require_curate(ctx.scope, ids.customer_id, ids.domain_id)
        pc_request = self._request(kind, request)
        planned = await handler.plan(ctx, pc_request)
        domain = planned.evidence.get("domain_id")
        if domain is not None and domain != ids.domain_id:
            raise target_domain_mismatch()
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
        self._require_curate(ctx.scope, ids.customer_id, ids.domain_id)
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
    violations: ViolationStore | None = None,
) -> PlatformControlConnector:
    """The connector with all five handlers over the given stores (no I/O happens here).

    PRP-105 definition and binding stores plus ``PolicyLifecycle`` (``governance_policy_publish``,
    ``enforcement_mode_change``), PRP-103's capture policy store (``capture_policy_change``), the
    catalog repository (``agent_version_*``), the prior-state snapshot store, the audit
    repository (apply/rollback records and the capture change's own audit) and the worker's
    ``ScopeProvider``. ``deployment_cloud`` is the deployment's cloud; a target in another cloud
    is refused ``cloud_boundary_mismatch``. With the PRP-105 ``violations`` store, a verified
    ``agent_version_suspend`` resolves the violations its evidence names (PRP-109 D3); without
    it (the API's validation-only copy) nothing is resolved.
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
    fix_resolver = (
        None
        if violations is None
        else ViolationFixResolver(
            violations, audit=audit, scopes=scopes, deployment_cloud=deployment_cloud, clock=clock
        )
    )
    return PlatformControlConnector(
        handlers,
        audit=audit,
        scopes=scopes,
        deployment_cloud=deployment_cloud,
        clock=clock,
        fix_resolver=fix_resolver,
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
    #: PRP-105 violations, for resolving what a verified suspend fixed (PRP-109 D3). The worker
    #: must pass it; ``None`` (the API's validation-only copy) resolves nothing.
    violations: ViolationStore | None = None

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
            violations=self.violations,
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
