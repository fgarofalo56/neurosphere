"""Edge-assert service (PRP-76 item 3): one declared edge, authorized and audited.

Order of checks (every refusal writes a denial record and stores nothing):

1. both ids are canonical and name the server identity's cloud and customer (else 403
   ``scope_mismatch``; a malformed id is 422 ``invalid_entity_id``);
2. the relation is on the allowlist and both ids carry an allowed entity type (422
   ``relation_not_allowed``, ``source_type_not_allowed``, ``target_type_not_allowed``);
3. the source is loaded with the caller's scope (404 ``source_not_found``, the same answer for a
   missing and an out-of-scope entity) and its domain is one the caller may curate (403
   ``domain_not_curatable``);
4. the target is readable by the caller (404 ``target_not_found``).

The edge id is deterministic, so a repeat is the same edge: it is returned unchanged (evidence is
never rewritten) and ``created`` is false. A new edge is written inside ``run_audited_mutation``
on the source domain's chain with operation ``catalog.edge_assert``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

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
from neurosphere_core.catalog import CatalogEdge, CatalogRepository, format_timestamp
from neurosphere_core.catalog.repo.documents import dump, entity_domain, parse_edge
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.scope import IdentityScope

from neurosphere_api.catalog.edges.models import EdgeAssertionRequest

__all__ = ["ALLOWED_RELATIONS", "ASSERT_OPERATION", "AssertResult", "EdgeAssertionService"]

ASSERT_OPERATION: Final = "catalog.edge_assert"
#: Provenance source of every declared edge written here (a token, not a connector).
PROVENANCE_SOURCE: Final = "neurosphere-declared"
_SLUG_LENGTH: Final = 24

#: relation -> (allowed source entity types, allowed target entity types) (PRP-76 row 7).
ALLOWED_RELATIONS: Final[dict[str, tuple[frozenset[str], frozenset[str]]]] = {
    "owned_by": (
        frozenset({"agent", "tool", "service", "model_deployment", "grounding_source"}),
        frozenset({"owner"}),
    ),
    "reads": (frozenset({"agent"}), frozenset({"grounding_source"})),
    "writes": (frozenset({"agent"}), frozenset({"grounding_source"})),
}

Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class AssertResult:
    edge: CatalogEdge
    created: bool


@dataclass(frozen=True, slots=True)
class _Parts:
    cloud: str
    customer: str
    source_segment: str
    entity_type: str


def _refusal(exc: BaseException) -> str:
    if isinstance(exc, NeuroSphereError):
        reason = getattr(exc, "reason", None)
        return reason if isinstance(reason, str) and reason else exc.code
    return "error"


def _parts(entity_id: str) -> _Parts:
    segments = entity_id.split(":")
    if len(segments) < 5 or not all(segments[:5]):
        raise InvalidSchemaError("the id is not a canonical id", reason="invalid_entity_id")
    return _Parts(segments[0], segments[1], segments[2], segments[3])


def edge_id_for(
    cloud: str, customer: str, segment: str, relation: str, source: str, target: str
) -> str:
    """Deterministic canonical edge id: the same source, relation and target is the same edge."""
    digest = hashlib.sha256(f"{source}|{relation}|{target}".encode()).hexdigest()
    return f"{cloud}:{customer}:{segment}:{relation}:{digest[:_SLUG_LENGTH]}"


class EdgeAssertionService:
    """Declared-edge writes over a ``CatalogRepository`` (protocol only) and the audit log."""

    def __init__(self, repository: CatalogRepository, audit: AuditRepository, clock: Clock) -> None:
        self._repo = repository
        self._audit = audit
        self._clock = clock

    def _curate_domains(self, scope: IdentityScope) -> frozenset[str]:
        held = domains_with_permission(scope, Permission.CATALOG_CURATE, now=self._clock())
        return held & frozenset(scope.allowed_domains)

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
        """Record a refused request on a domain chain of the caller's own customer.

        ``domain`` is the source's domain when it was loaded, else one of the caller's curate
        domains; with neither there is no chain to write to. A request that names a foreign
        entity carries no subject, so a foreign id is never stored.
        """
        chosen = domain if domain else next(iter(sorted(self._curate_domains(scope))), None)
        if chosen is None:
            return
        ctx = AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=ASSERT_OPERATION, channel="rest"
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

    async def assert_edge(
        self, scope: IdentityScope, body: EdgeAssertionRequest, *, correlation_id: str
    ) -> AssertResult:
        source_parts = target_parts = None
        try:
            source_parts = _parts(body.source_id)
            target_parts = _parts(body.target_id)
            for parts in (source_parts, target_parts):
                if parts.cloud != str(scope.cloud) or parts.customer != str(scope.customer_id):
                    raise ForbiddenError(
                        "the entity belongs to another cloud or customer", reason="scope_mismatch"
                    )
            allowed = ALLOWED_RELATIONS.get(body.relation_type)
            if allowed is None:
                raise InvalidSchemaError(
                    "the relation cannot be asserted here", reason="relation_not_allowed"
                )
            if source_parts.entity_type not in allowed[0]:
                raise InvalidSchemaError(
                    "the source type is not allowed for this relation",
                    reason="source_type_not_allowed",
                )
            if target_parts.entity_type not in allowed[1]:
                raise InvalidSchemaError(
                    "the target type is not allowed for this relation",
                    reason="target_type_not_allowed",
                )
        except (ForbiddenError, InvalidSchemaError) as exc:
            await self._deny(scope, exc, correlation_id=correlation_id, domain=None)
            raise
        assert source_parts is not None  # narrowing only; the try block returned or raised

        source = await self._repo.get_entity(scope, body.source_id)
        if source is None:
            missing = NotFoundError("the source entity was not found", reason="source_not_found")
            await self._deny(scope, missing, correlation_id=correlation_id, domain=None)
            raise missing
        source_doc = dump(source)
        domain = entity_domain(source_doc) or ""
        if domain not in self._curate_domains(scope):
            refused = ForbiddenError(
                "the source domain is not curatable by the caller", reason="domain_not_curatable"
            )
            await self._deny(
                scope,
                refused,
                correlation_id=correlation_id,
                domain=domain,
                subject_id=source.id,
                subject_type=source.entity_type,
            )
            raise refused
        target = await self._repo.get_entity(scope, body.target_id)
        if target is None:
            gone = NotFoundError("the target entity was not found", reason="target_not_found")
            await self._deny(
                scope,
                gone,
                correlation_id=correlation_id,
                domain=domain,
                subject_id=source.id,
                subject_type=source.entity_type,
            )
            raise gone

        edge_id = edge_id_for(
            source_parts.cloud,
            source_parts.customer,
            source_parts.source_segment,
            body.relation_type,
            body.source_id,
            body.target_id,
        )
        existing = await self._repo.get_edge(scope, edge_id)
        if existing is not None:
            return AssertResult(edge=existing, created=False)
        return await self._create(
            scope, body, edge_id=edge_id, domain=domain, correlation_id=correlation_id
        )

    def _build(
        self,
        scope: IdentityScope,
        body: EdgeAssertionRequest,
        *,
        edge_id: str,
        domain: str,
        correlation_id: str,
    ) -> CatalogEdge:
        now = format_timestamp(self._clock())
        document: dict[str, Any] = {
            "schema_version": "1.0.0",
            "id": edge_id,
            "relation_type": body.relation_type,
            "version": 1,
            "etag": "pending",
            "source_id": body.source_id,
            "target_id": body.target_id,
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
        return parse_edge(document)

    async def _create(
        self,
        scope: IdentityScope,
        body: EdgeAssertionRequest,
        *,
        edge_id: str,
        domain: str,
        correlation_id: str,
    ) -> AssertResult:
        edge = self._build(
            scope, body, edge_id=edge_id, domain=domain, correlation_id=correlation_id
        )
        ctx = AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=ASSERT_OPERATION, channel="rest"
        )
        subject = make_subject(edge_id, "edge")
        chain = domain_audit_chain_id(str(scope.customer_id), domain)

        async def mutate() -> AssertResult:
            try:
                stored = await self._repo.put_edge(scope, edge, None)
            except StaleVersionError:
                # A concurrent assertion created it first: the edge is the same by construction.
                current = await self._repo.get_edge(scope, edge_id)
                if current is None:
                    raise
                return AssertResult(edge=current, created=False)
            return AssertResult(edge=stored, created=True)

        def succeeded(result: AssertResult) -> AuditDraft:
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
                detail=f"{body.relation_type}:{'created' if result.created else 'existing'}",
            )

        def failed(exc: BaseException) -> AuditDraft:
            return build_after(ctx, subject, result="failed", verified=False, detail=_refusal(exc))

        return await run_audited_mutation(
            self._audit,
            chain,
            before=build_before(ctx, subject),
            mutate=mutate,
            after=succeeded,
            on_error=failed,
        )
