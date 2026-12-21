"""Safety-evaluation record routes (PRP-131 item 2), mounted at ``/api/v1/evaluation/safety``.

| Method | Path | Permission |
|---|---|---|
| GET | ``/domains/{domain}/subjects/{subject_id}/records`` | ``data.read`` |
| POST | ``/domains/{domain}/subjects/{subject_id}/records`` | ``catalog.curate`` |
| POST | ``.../records/from-evaluation/{evaluation_id}`` | ``catalog.curate`` |

The path ``{domain}`` is the authorization target (403 outside the scope, recorded). The permission
is checked before ANY lookup, so a caller who lacks it learns nothing about a subject, an
evaluation or a record: 403 comes before 404 and 422. A subject that is missing, in another domain
or outside the scope is one 404. ``customer_id``, ``recorded_by`` and ``recorded_at`` are never
taken from the request. A POST with a known idempotency key answers 200 with the stored record
(a replay changes nothing); the same key with another body is 409 ``safety_record_conflict``.
Allowed reads append one allowed-read record (domain and count only).

The product records results; it does not run attacks, grade them or state that anything is safe.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from neurosphere_core.auth.scope import Permission
from neurosphere_core.evaluation.safety import SafetyRecordService
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz import domain_from_path, require
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.evaluation.safety.dependencies import (
    installed_service,
    off_reason,
    require_service,
)
from neurosphere_api.evaluation.safety.models import RecordBody, RecordList, request_of
from neurosphere_api.evaluation.safety.service import correlation_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/evaluation/safety"

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
SubjectPath = Annotated[str, Path(min_length=1, max_length=512)]
EvaluationPath = Annotated[str, Path(min_length=1, max_length=300)]
Limit = Annotated[int, Query(ge=1, le=200)]
CurateScope = Annotated[
    IdentityScope, Depends(require(Permission.CATALOG_CURATE, domain_from_path("domain")))
]
ListAudit = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.DATA_READ, "safety.list", domain_from_path("domain"))),
]
Service = Annotated[SafetyRecordService, Depends(require_service)]


def build_router() -> APIRouter:
    router = APIRouter(tags=["evaluation"])
    records = "/domains/{domain}/subjects/{subject_id:path}/records"

    @router.get(records, response_model=RecordList)
    async def list_records(
        request: Request,
        domain: DomainPath,
        subject_id: SubjectPath,
        audit: ListAudit,
        limit: Limit = 50,
    ) -> RecordList:
        service = installed_service(request)
        if service is None:
            await audit.allowed([domain], 0)
            return RecordList(
                available=False, unavailable_reason=off_reason(request), items=[], truncated=False
            )
        found = await service.list_records(
            audit.scope, domain, subject_id, limit=limit, correlation_id=correlation_of(request)
        )
        await audit.allowed([domain], len(found.items))
        return RecordList(available=True, items=list(found.items), truncated=found.truncated)

    @router.post(
        records, response_model=SafetyEvaluationRecord, status_code=status.HTTP_201_CREATED
    )
    async def record(
        request: Request,
        response: Response,
        domain: DomainPath,
        subject_id: SubjectPath,
        body: RecordBody,
        scope: CurateScope,
        service: Service,
    ) -> SafetyEvaluationRecord:
        outcome = await service.record(
            scope, domain, subject_id, request_of(body), correlation_id=correlation_of(request)
        )
        if not outcome.created:
            response.status_code = status.HTTP_200_OK
        return outcome.record

    @router.post(
        records + "/from-evaluation/{evaluation_id:path}",
        response_model=SafetyEvaluationRecord,
        status_code=status.HTTP_201_CREATED,
    )
    async def record_from_evaluation(
        request: Request,
        response: Response,
        domain: DomainPath,
        subject_id: SubjectPath,
        evaluation_id: EvaluationPath,
        scope: CurateScope,
        service: Service,
    ) -> SafetyEvaluationRecord:
        outcome = await service.record_from_evaluation(
            scope, domain, subject_id, evaluation_id, correlation_id=correlation_of(request)
        )
        if not outcome.created:
            response.status_code = status.HTTP_200_OK
        return outcome.record

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
