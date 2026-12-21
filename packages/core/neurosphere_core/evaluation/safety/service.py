"""Recording and listing safety records (PRP-131 item 2): authorization, scope, idempotency, audit.

Order on every path: (1) the permission on the path domain is checked at execution time, a refusal
is a recorded denial and nothing else is looked up (so a caller without the permission cannot
learn whether a subject or an evaluation exists); (2) the subject is read from the catalog WITH THE
CALLER'S SCOPE and must be an agent version or model deployment of that domain, else the same 404
for a missing, foreign or out-of-scope subject; (3) only then the request body or the evaluation
result is used.

``recorded_by`` and ``recorded_at`` are set here from the server-derived scope and clock; the
caller supplies neither. Audit detail is ids, the request digest and reason codes only: no
evidence pointer, category token or tool name is written to an audit record or a log line.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult
from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord

from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_after,
    build_before,
    build_denied,
    domain_audit_chain_id,
    run_audited_mutation,
)
from neurosphere_core.audit.builders import Channel, DenialCode, make_subject
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.auth.scope.permissions import Permission, permits
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    NotFoundError,
    ValidationIssue,
)
from neurosphere_core.evaluation.safety.from_evaluation import (
    record_from_evaluation_result,
)
from neurosphere_core.evaluation.safety.models import (
    OPERATION_RECORD,
    OPERATION_RECORD_FROM_EVALUATION,
    SAFETY_ENTITY_TYPE,
    SAFETY_SCHEMA_VERSION,
    SafetyRecordRequest,
    idempotent_record_id,
    request_digest,
    safety_record_canonical_id,
    validate_record,
)
from neurosphere_core.evaluation.safety.reader import SafetyEvaluationReader, SafetyRecordList
from neurosphere_core.evaluation.safety.store import PutResult, SafetyEvaluationStore
from neurosphere_core.scope import IdentityScope

__all__ = [
    "EVALUATION_NOT_FOUND",
    "RECORDABLE_TYPES",
    "SAFETY_PERMISSION_MISSING",
    "SUBJECT_KIND_UNSUPPORTED",
    "SUBJECT_NOT_FOUND",
    "RecordOutcome",
    "SafetyRecordService",
    "SubjectInfo",
    "SubjectLookup",
]

SAFETY_PERMISSION_MISSING: Final = "safety_permission_missing"
SUBJECT_NOT_FOUND: Final = "safety_subject_not_found"
EVALUATION_NOT_FOUND: Final = "evaluation_not_found"
SUBJECT_KIND_UNSUPPORTED: Final = "safety_subject_kind_unsupported"
PERSON_REQUIRED: Final = "principal_required"
RECORDABLE_TYPES: Final = frozenset({"agent_version", "model_deployment"})
_PRINCIPAL: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]{1,128}:entra:(person|principal):p-[0-9a-f]{64}$"
)
_CANONICAL: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._/=-]+$"
)
_log = logging.getLogger(__name__)
PermissionCheck = Callable[[IdentityScope, Permission, str, datetime], bool]
Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _default_check(
    scope: IdentityScope, permission: Permission, domain_id: str, now: datetime
) -> bool:
    return permits(scope, permission, now=now, domain_id=domain_id)


@dataclass(frozen=True, slots=True)
class SubjectInfo:
    entity_type: str
    domain_id: str


SubjectLookup = Callable[[IdentityScope, str], Awaitable[SubjectInfo | None]]
"""Reads the subject through the catalog with the caller's own scope (``None`` = not visible)."""


class EvaluationSource(Protocol):
    async def get_result(
        self, scope: IdentityScope, domain: str, evaluation_id: str
    ) -> EvaluationResult | None: ...


@dataclass(frozen=True, slots=True)
class RecordOutcome:
    record: SafetyEvaluationRecord
    created: bool


def _principal_id(scope: IdentityScope) -> str:
    principal = scope.to_contract().principal.principal_id
    return str(getattr(principal, "root", principal))


def _ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _reason(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None) if isinstance(exc, NeuroSphereError) else None
    return reason if isinstance(reason, str) and reason else "error"


class SafetyRecordService:
    def __init__(
        self,
        store: SafetyEvaluationStore,
        audit: AuditRepository,
        subjects: SubjectLookup,
        evaluations: EvaluationSource | None,
        *,
        permission_check: PermissionCheck = _default_check,
        clock: Clock = _utc_now,
    ) -> None:
        self._store = store
        self._audit = audit
        self._subjects = subjects
        self._evaluations = evaluations
        self._check = permission_check
        self._clock = clock
        self._reader = SafetyEvaluationReader(store, permission_check=permission_check, clock=clock)

    @property
    def reader(self) -> SafetyEvaluationReader:
        return self._reader

    # -- shared checks ---------------------------------------------------------------------

    def _ctx(
        self, scope: IdentityScope, correlation_id: str, operation: str, channel: Channel | None
    ) -> AuditContext:
        return AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=operation, channel=channel
        )

    async def _deny(
        self,
        scope: IdentityScope,
        domain_id: str,
        ctx: AuditContext,
        code: DenialCode,
        reason: str,
        canonical: str | None = None,
        entity_type: str = "agent_version",
    ) -> None:
        if not domain_id.startswith(f"{scope.cloud}:{scope.customer_id}:"):
            return
        subject = None
        if canonical is not None and _CANONICAL.fullmatch(canonical):
            subject = make_subject(canonical, entity_type)
        try:
            chain = domain_audit_chain_id(scope.customer_id, domain_id)
        except InvalidSchemaError:
            return  # a domain id no chain can encode: the refusal still stands
        await self._audit.append(
            chain, build_denied(ctx, code=code, reason=reason, subject=subject)
        )

    async def _authorize(
        self, scope: IdentityScope, domain_id: str, permission: Permission, ctx: AuditContext
    ) -> None:
        if not self._check(scope, permission, domain_id, self._clock()):
            await self._deny(scope, domain_id, ctx, "forbidden", SAFETY_PERMISSION_MISSING)
            raise ForbiddenError(
                "the caller lacks the permission in this domain", reason=SAFETY_PERMISSION_MISSING
            )

    async def _subject(
        self,
        scope: IdentityScope,
        domain_id: str,
        subject_id: str,
        ctx: AuditContext,
        *,
        recording: bool,
    ) -> SubjectInfo:
        found = await self._subjects(scope, subject_id)
        if found is None or found.domain_id != domain_id:
            await self._deny(scope, domain_id, ctx, "not_found", SUBJECT_NOT_FOUND, subject_id)
            raise NotFoundError("not found", reason=SUBJECT_NOT_FOUND)
        if recording and found.entity_type not in RECORDABLE_TYPES:
            await self._deny(
                scope, domain_id, ctx, "invalid_schema", SUBJECT_KIND_UNSUPPORTED, subject_id
            )
            raise InvalidSchemaError(
                "a record is made against an agent version or a model deployment",
                errors=[ValidationIssue("/subject_id", "unsupported subject kind")],
                reason=SUBJECT_KIND_UNSUPPORTED,
            )
        return found

    async def _recorder(self, scope: IdentityScope, domain_id: str, ctx: AuditContext) -> str:
        principal = _principal_id(scope)
        if not _PRINCIPAL.fullmatch(principal):
            await self._deny(scope, domain_id, ctx, "invalid_schema", PERSON_REQUIRED)
            raise InvalidSchemaError(
                "only a person or a service principal can record this",
                errors=[ValidationIssue("/principal", "principal required")],
                reason=PERSON_REQUIRED,
            )
        return principal

    async def _persist(
        self,
        scope: IdentityScope,
        domain_id: str,
        ctx: AuditContext,
        record: SafetyEvaluationRecord,
        digest: str,
        detail: str,
    ) -> RecordOutcome:
        existing = await self._store.get(scope.customer_id, domain_id, record.record_id.root)
        if existing is not None and existing.request_digest == digest:
            return RecordOutcome(existing.record, False)  # a replay: nothing changes, no audit
        state: dict[str, Any] = {
            "record_id": record.record_id.root,
            "subject_id": record.subject_id,
            "request_digest": digest,
        }
        subject = make_subject(
            safety_record_canonical_id(scope.cloud, scope.customer_id, record.record_id.root),
            SAFETY_ENTITY_TYPE,
            state=state,
        )

        async def mutate() -> PutResult:
            return await self._store.put(record, request_digest=digest)

        result = await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(scope.customer_id, domain_id),
            before=build_before(ctx, subject),
            mutate=mutate,
            after=lambda _: build_after(
                ctx, subject, result="succeeded", verified=True, detail=detail
            ),
            on_error=lambda exc: build_after(
                ctx, subject, result="failed", verified=False, detail=_reason(exc)
            ),
        )
        return RecordOutcome(result.stored.record, result.created)

    # -- reads -----------------------------------------------------------------------------

    async def list_records(
        self,
        scope: IdentityScope,
        domain_id: str,
        subject_id: str,
        *,
        limit: int,
        correlation_id: str,
    ) -> SafetyRecordList:
        ctx = self._ctx(scope, correlation_id, "safety.list", "rest")
        await self._authorize(scope, domain_id, Permission.DATA_READ, ctx)
        await self._subject(scope, domain_id, subject_id, ctx, recording=False)
        return await self._reader.list_for(scope, subject_id, limit=limit, domain_id=domain_id)

    # -- writes ----------------------------------------------------------------------------

    async def record(
        self,
        scope: IdentityScope,
        domain_id: str,
        subject_id: str,
        data: SafetyRecordRequest,
        *,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> RecordOutcome:
        ctx = self._ctx(scope, correlation_id, OPERATION_RECORD, channel)
        await self._authorize(scope, domain_id, Permission.CATALOG_CURATE, ctx)
        await self._subject(scope, domain_id, subject_id, ctx, recording=True)
        principal = await self._recorder(scope, domain_id, ctx)
        counts = dict(data.findings or {})
        dataset = (
            None
            if data.dataset_id is None and data.dataset_version is None
            else {"dataset_id": data.dataset_id, "dataset_version": data.dataset_version}
        )
        record = validate_record(
            {
                "schema_version": SAFETY_SCHEMA_VERSION,
                "record_id": idempotent_record_id(
                    scope.customer_id, domain_id, subject_id, principal, data.idempotency_key
                ),
                "cloud": scope.cloud,
                "customer_id": scope.customer_id,
                "domain_id": domain_id,
                "subject_id": subject_id,
                "method": data.method,
                "origin": "imported",
                "tool_ref": data.tool_ref,
                "attack_categories": list(data.attack_categories),
                "performed_at": data.performed_at,
                "performed_by": data.performed_by,
                "findings_by_severity": {
                    level: counts.get(level)
                    for level in ("critical", "high", "medium", "low", "info")
                },
                "passed": data.passed,
                "evidence_refs": list(data.evidence_refs),
                "imported_artifact_sha256": data.imported_artifact_sha256,
                "dataset": dataset,
                "recorded_by": principal,
                "recorded_at": _ts(self._clock()),
            }
        )
        return await self._persist(
            scope, domain_id, ctx, record, request_digest(data), "safety_recorded"
        )

    async def record_from_evaluation(
        self,
        scope: IdentityScope,
        domain_id: str,
        subject_id: str,
        evaluation_id: str,
        *,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> RecordOutcome:
        ctx = self._ctx(scope, correlation_id, OPERATION_RECORD_FROM_EVALUATION, channel)
        await self._authorize(scope, domain_id, Permission.CATALOG_CURATE, ctx)
        await self._subject(scope, domain_id, subject_id, ctx, recording=True)
        principal = await self._recorder(scope, domain_id, ctx)
        if self._evaluations is None:
            raise DependencyTransientError(
                "the evaluation store is not configured", reason="evaluation_unconfigured"
            )
        result = await self._evaluations.get_result(scope, domain_id, evaluation_id)
        # One answer for a missing, foreign, out-of-scope or other-subject evaluation.
        if (
            result is None
            or result.domain_id.root != domain_id
            or result.subject_id.root != subject_id
            or result.customer_id != scope.customer_id
            or result.cloud != scope.cloud
        ):
            await self._deny(scope, domain_id, ctx, "not_found", EVALUATION_NOT_FOUND, subject_id)
            raise NotFoundError("not found", reason=EVALUATION_NOT_FOUND)
        record = record_from_evaluation_result(result, principal, self._clock())
        digest = sha256_digest({"evaluation_id": evaluation_id, "recorded_by": principal})
        return await self._persist(
            scope, domain_id, ctx, record, digest, "safety_recorded_from_evaluation"
        )
