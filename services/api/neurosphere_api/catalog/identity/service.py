"""Run-as declaration and identity view (PRP-118 item 5).

Run-as checks, in order (every refusal writes a denial record and stores nothing):

1. the path domain is one the caller may curate NOW (``catalog.curate`` rechecked against the
   clock at execution, intersected with the scope's allowed domains; else 403
   ``domain_not_curatable``);
2. the subject id is canonical, names the server identity's cloud and customer (403
   ``scope_mismatch``) and is a run-as source type (422 ``subject_type_not_allowed``);
3. the identity names a valid client id or resource id (422 ``invalid_identity_ref``);
4. the subject loads with the caller's scope and lies in the path domain (404
   ``subject_not_found``, the same answer for missing, out of scope and another domain).

The identity id is deterministic (cloud, customer, client id or resource id), so a repeat reuses
the entity; it is created only when absent, with ``discovery: declared``. An identity id that
exists outside the caller's scope is 409 ``stale_version`` with reason ``identity_not_in_scope``
(its domain is not revealed). The ``runs_as`` edge is ``declared``/``asserted`` on the subject's
domain. Both writes run inside
``run_audited_mutation`` on the domain chain with operation ``catalog.identity_declare``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from neurosphere_contracts.catalog.v1.runs_as import RunsAsRelation
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from neurosphere_core.audit import (
    AuditContext,
    AuditDraft,
    AuditRepository,
    build_after,
    build_before,
    build_denied,
    make_subject,
    run_audited_mutation,
)
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.catalog import CatalogRepository, format_timestamp
from neurosphere_core.catalog.identity import (
    RUN_AS_SUBJECT_TYPES,
    SubjectIdentityView,
    identity_view,
    normalise_client_id,
    normalise_resource_id,
    runs_as_edge_id,
    workload_identity_id,
)
from neurosphere_core.catalog.repo.documents import dump, entity_domain, parse_edge, parse_entity
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.scope import IdentityScope

from neurosphere_api.catalog.identity.models import RunAsRequest

__all__ = [
    "DECLARE_OPERATION",
    "PROVENANCE_SOURCE",
    "READ_OPERATION",
    "RunAsResult",
    "RunAsService",
    "readable_domain",
    "subject_view",
]

DECLARE_OPERATION: Final = "catalog.identity_declare"
READ_OPERATION: Final = "catalog.identity_read"
PROVENANCE_SOURCE: Final = "neurosphere-declared"

Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class RunAsResult:
    identity: WorkloadIdentity
    edge: RunsAsRelation
    identity_created: bool
    edge_created: bool


def _refusal(exc: BaseException) -> str:
    if isinstance(exc, NeuroSphereError):
        reason = getattr(exc, "reason", None)
        return reason if isinstance(reason, str) and reason else exc.code
    return "error"


def _domains_with(scope: IdentityScope, permission: Permission, now: datetime) -> frozenset[str]:
    return domains_with_permission(scope, permission, now=now) & frozenset(scope.allowed_domains)


def readable_domain(scope: IdentityScope, domain: str, now: datetime) -> bool:
    """``data.read`` holds on ``domain`` now (execution-time recheck of the read route)."""
    return domain in _domains_with(scope, Permission.DATA_READ, now)


async def subject_view(
    repo: CatalogRepository, scope: IdentityScope, domain: str, entity_id: str, *, now: datetime
) -> SubjectIdentityView:
    """The subject's identity view, or 404 ``subject_not_found`` when the subject is missing, out
    of scope, not a run-as subject type, in another domain, or the domain is not readable now."""
    missing = NotFoundError("the subject was not found", reason="subject_not_found")
    if not readable_domain(scope, domain, now):
        raise missing
    view = await identity_view(repo, scope, entity_id, now=now)
    if view is None:
        raise missing
    subject = await repo.get_entity(scope, entity_id)
    if subject is None or entity_domain(dump(subject)) != domain:
        raise missing
    return view


class RunAsService:
    """Declared run-as writes over a ``CatalogRepository`` and the audit log."""

    def __init__(self, repository: CatalogRepository, audit: AuditRepository, clock: Clock) -> None:
        self._repo = repository
        self._audit = audit
        self._clock = clock

    async def _deny(
        self,
        scope: IdentityScope,
        exc: NeuroSphereError,
        *,
        correlation_id: str,
        domain: str | None,
        subject_id: str | None = None,
        subject_type: str | None = None,
    ) -> None:
        """Denial record on a curatable domain chain of the caller's own customer; a foreign id is
        never stored."""
        curatable = _domains_with(scope, Permission.CATALOG_CURATE, self._clock())
        chosen = domain if domain in curatable else next(iter(sorted(curatable)), None)
        if chosen is None:
            return
        ctx = AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=DECLARE_OPERATION, channel="rest"
        )
        subject = (
            make_subject(subject_id, subject_type)
            if subject_id is not None and subject_type is not None
            else None
        )
        await self._audit.append(
            domain_audit_chain_id(str(scope.customer_id), chosen),
            build_denied(ctx, code=exc.code, reason=_refusal(exc), subject=subject),
        )

    def _check(self, scope: IdentityScope, domain: str, body: RunAsRequest) -> str:
        """Pre-load checks 1-3; returns the identity id."""
        if domain not in _domains_with(scope, Permission.CATALOG_CURATE, self._clock()):
            raise ForbiddenError(
                "the domain is not curatable by the caller", reason="domain_not_curatable"
            )
        parts = body.subject_id.split(":")
        if len(parts) < 5 or not all(parts[:5]):
            raise InvalidSchemaError("the id is not a canonical id", reason="invalid_entity_id")
        if parts[0] != str(scope.cloud) or parts[1] != str(scope.customer_id):
            raise ForbiddenError(
                "the subject belongs to another cloud or customer", reason="scope_mismatch"
            )
        if parts[3] not in RUN_AS_SUBJECT_TYPES:
            raise InvalidSchemaError(
                "this entity type cannot run as an identity", reason="subject_type_not_allowed"
            )
        if body.client_id is None and body.resource_id is None:
            raise InvalidSchemaError(
                "a client_id or a resource_id is required", reason="invalid_identity_ref"
            )
        try:
            if body.client_id is not None:
                normalise_client_id(body.client_id)
            if body.resource_id is not None:
                normalise_resource_id(body.resource_id)
            return workload_identity_id(
                str(scope.cloud),
                str(scope.customer_id),
                client_id=body.client_id,
                resource_id=body.resource_id,
            )
        except ValueError as exc:
            raise InvalidSchemaError(str(exc), reason="invalid_identity_ref") from None

    async def declare(
        self, scope: IdentityScope, domain: str, body: RunAsRequest, *, correlation_id: str
    ) -> RunAsResult:
        try:
            identity_id = self._check(scope, domain, body)
        except (ForbiddenError, InvalidSchemaError) as exc:
            await self._deny(scope, exc, correlation_id=correlation_id, domain=domain)
            raise
        subject = await self._repo.get_entity(scope, body.subject_id)
        if subject is None or entity_domain(dump(subject)) != domain:
            missing = NotFoundError("the subject was not found", reason="subject_not_found")
            await self._deny(scope, missing, correlation_id=correlation_id, domain=domain)
            raise missing

        edge_id = runs_as_edge_id(str(scope.cloud), str(scope.customer_id), subject.id, identity_id)
        ctx = AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=DECLARE_OPERATION, channel="rest"
        )
        audit_subject = make_subject(edge_id, "edge")

        async def mutate() -> RunAsResult:
            # Recheck at execution: a role that lapsed since the request began writes nothing.
            if domain not in _domains_with(scope, Permission.CATALOG_CURATE, self._clock()):
                raise ForbiddenError(
                    "the domain is not curatable by the caller", reason="domain_not_curatable"
                )
            identity, identity_created = await self._ensure_identity(
                scope, domain, identity_id, body
            )
            edge, edge_created = await self._ensure_edge(
                scope, domain, edge_id, subject.id, identity_id, correlation_id
            )
            return RunAsResult(identity, edge, identity_created, edge_created)

        def succeeded(result: RunAsResult) -> AuditDraft:
            return build_after(
                ctx,
                make_subject(
                    edge_id,
                    "edge",
                    target_version=str(result.edge.version.root),
                    state=dump(result.edge),
                ),
                result="succeeded",
                verified=True,
                detail=(
                    f"identity={'created' if result.identity_created else 'existing'}:"
                    f"runs_as={'created' if result.edge_created else 'existing'}"
                ),
            )

        def failed(exc: BaseException) -> AuditDraft:
            return build_after(
                ctx, audit_subject, result="failed", verified=False, detail=_refusal(exc)
            )

        return await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(str(scope.customer_id), domain),
            before=build_before(ctx, audit_subject),
            mutate=mutate,
            after=succeeded,
            on_error=failed,
        )

    async def _ensure_identity(
        self, scope: IdentityScope, domain: str, identity_id: str, body: RunAsRequest
    ) -> tuple[WorkloadIdentity, bool]:
        existing = await self._repo.get_entity(scope, identity_id)
        if isinstance(existing, WorkloadIdentity):
            return existing, False
        now = format_timestamp(self._clock())
        client = normalise_client_id(body.client_id) if body.client_id else None
        resource = body.resource_id.strip() if body.resource_id else None
        name = body.display_name or (f"client {client}" if client else (resource or identity_id))
        document: dict[str, Any] = {
            "schema_version": "1.0.0",
            "id": identity_id,
            "entity_type": "workload_identity",
            "version": 1,
            "etag": "pending",
            "lifecycle_status": "active",
            "created_at": now,
            "updated_at": now,
            "cloud": str(scope.cloud),
            "customer_id": str(scope.customer_id),
            "domain_id": domain,
            "display_name": name[:200],
            "identity_kind": body.identity_kind,
            "client_id": client,
            "resource_id": resource,
            "discovery": "declared",
            "source_connector_id": None,
        }
        entity = parse_entity(document)
        try:
            stored = await self._repo.create_entity(scope, entity)
        except (StaleVersionError, InvalidSchemaError):
            # The id exists (a concurrent declare, or a domain the caller cannot read).
            current = await self._repo.get_entity(scope, identity_id)
            if isinstance(current, WorkloadIdentity):
                return current, False
            raise StaleVersionError(
                "the identity is registered outside the caller's scope",
                reason="identity_not_in_scope",
            ) from None
        assert isinstance(stored, WorkloadIdentity)
        return stored, True

    async def _ensure_edge(
        self,
        scope: IdentityScope,
        domain: str,
        edge_id: str,
        subject_id: str,
        identity_id: str,
        correlation_id: str,
    ) -> tuple[RunsAsRelation, bool]:
        existing = await self._repo.get_edge(scope, edge_id)
        if isinstance(existing, RunsAsRelation):
            return existing, False
        now = format_timestamp(self._clock())
        edge = parse_edge(
            {
                "schema_version": "1.0.0",
                "id": edge_id,
                "relation_type": "runs_as",
                "version": 1,
                "etag": "pending",
                "source_id": subject_id,
                "target_id": identity_id,
                "cloud": str(scope.cloud),
                "customer_id": str(scope.customer_id),
                "domain_id": domain,
                "provenance": {
                    "method": "declared",
                    "source_id": PROVENANCE_SOURCE,
                    "recorded_at": now,
                },
                "evidence_ids": [f"declared:{correlation_id}"],
                "security_evidence_ids": [],
                "confidence": 1.0,
                "first_observed": now,
                "last_observed": now,
                "validity": {"valid_from": now, "valid_to": None},
                "status": "asserted",
                "lock": {"locked": False},
                "created_at": now,
                "updated_at": now,
            }
        )
        try:
            stored = await self._repo.put_edge(scope, edge, None)
        except StaleVersionError:
            current = await self._repo.get_edge(scope, edge_id)
            if not isinstance(current, RunsAsRelation):
                raise
            return current, False
        assert isinstance(stored, RunsAsRelation)
        return stored, True
