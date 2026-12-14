"""Audit of runner-built sink mutations, through the existing before/after pattern (PRP-117).

``run_audited_mutation`` writes the ``before`` record first (a failed audit write aborts the
mutation), then the mutation, then the ``after`` record. Records carry the target id and a
machine detail code only: never exception text, a field value or a vendor body.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar, runtime_checkable

from neurosphere_core.audit import AuditRepository
from neurosphere_core.audit.builders import (
    AuditContext,
    AuditDraft,
    build_after,
    build_before,
    make_subject,
)
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.audit.repository import run_audited_mutation
from neurosphere_core.scope import IdentityScope

from neurosphere_workers.connector_runner.reasons import reason_of

__all__ = ["EstateAuditor", "ScopeSource"]

_T = TypeVar("_T")


@runtime_checkable
class ScopeSource(Protocol):
    """The worker's derived scope (``projections.catalog.scope.ScopeProvider`` satisfies this)."""

    async def get(self) -> IdentityScope: ...


class EstateAuditor:
    def __init__(self, repository: AuditRepository, scopes: ScopeSource, customer_id: str) -> None:
        self._repository = repository
        self._scopes = scopes
        self._customer = customer_id

    async def mutate(
        self,
        *,
        operation: str,
        domain_id: str,
        canonical_id: str,
        entity_type: str,
        mutate: Callable[[], Awaitable[_T]],
        detail: str,
    ) -> _T:
        scope = await self._scopes.get()
        ctx = AuditContext.from_scope(
            scope,
            correlation_id=f"estate-{uuid.uuid4().hex[:16]}",
            operation=operation,
            channel="worker",
        )
        subject = make_subject(canonical_id, entity_type)

        def succeeded(_result: _T) -> AuditDraft:
            return build_after(ctx, subject, result="succeeded", verified=False, detail=detail)

        def failed(exc: BaseException) -> AuditDraft:
            return build_after(
                ctx, subject, result="failed", verified=False, detail=f"refused={reason_of(exc)}"
            )

        return await run_audited_mutation(
            self._repository,
            domain_audit_chain_id(self._customer, domain_id),
            before=build_before(ctx, subject),
            mutate=mutate,
            after=succeeded,
            on_error=failed,
        )
