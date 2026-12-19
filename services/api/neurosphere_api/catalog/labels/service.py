"""Label mappings, unmapped labels and label status (PRP-120 item 5).

* Reads need ``data.read`` on the path domain, rechecked here against the clock.
* A mapping replace needs ``catalog.curate`` on the path domain, rechecked at execution inside the
  audited mutation. It is an ``If-Match`` guarded write of an ``admin_config`` document of kind
  ``label_mapping`` (id = ``mapping_id``), audited on the admin-config chain.
  A refusal writes a denial record and stores nothing.
* The mapping document carries the caller's cloud and customer and the PATH domain; any such key
  in the body is ignored. A mapping id that exists in another domain is 404 ``mapping_not_found``.
* Connection state comes from the coverage plane when it is installed; without it every system is
  ``not_connected``. A failed read of mappings or connection state never lowers an answer: the
  status says ``partial`` (``labels_unavailable``) and the access engine keeps NeuroSphere's own
  values.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, Final

from fastapi import Request
from neurosphere_contracts.admin.v1.admin_config_document import AdminConfigDocument
from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
from neurosphere_contracts.catalog.v1.label_mapping import LabelMapping
from neurosphere_core.admin import admin_config_chain_id
from neurosphere_core.admin.store import AdminConfigRepository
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
from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.catalog.labels import (
    LABEL_MAPPING_KIND,
    LabelCoverage,
    LabelMappingStore,
    LabelResolver,
    SystemConnection,
    build_coverage,
    label_key,
)
from neurosphere_core.catalog.protocol import EntityFilter
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    NotFoundError,
    ValidationIssue,
)
from neurosphere_core.paging import PageRequest
from neurosphere_core.scope import IdentityScope

from neurosphere_api.catalog.labels.models import (
    MappingEntryBody,
    MappingPut,
    MappingView,
    StatusResponse,
    SystemStatus,
    UnmappedLabel,
)

__all__ = [
    "MAPPINGS_READ_OPERATION",
    "MAPPING_REPLACE_OPERATION",
    "STATE_ATTRIBUTE",
    "STATUS_OPERATION",
    "CoverageConnections",
    "LabelAdminService",
    "label_repository",
    "label_resolver",
]

MAPPINGS_READ_OPERATION: Final = "catalog.label_mappings_read"
STATUS_OPERATION: Final = "catalog.label_status"
MAPPING_REPLACE_OPERATION: Final = "catalog.label_mapping_replace"
#: ``app.state`` attribute a deployment (or a test) may set to an ``AdminConfigRepository``.
STATE_ATTRIBUTE: Final = "label_config_repository"
#: Server ceiling for the assets one status or unmapped call scans.
MAX_SCAN: Final = 500
_SYSTEMS: Final = ("purview", "unity_catalog")
_NOT_CONFIGURED: Final = frozenset({"not_configured", "not_built", "disabled"})

Clock = Callable[[], datetime]


def label_repository(request: Request) -> AdminConfigRepository | None:
    """The admin configuration store the label routes read and write, or ``None``.

    An explicit ``app.state.label_config_repository`` wins; else the repository the connector
    admin plane already holds (the same ``admin_config`` container). Nothing else is guessed.
    """
    explicit = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if isinstance(explicit, AdminConfigRepository):
        return explicit
    plane = getattr(request.app.state, "admin_connectors", None)
    admin = getattr(plane, "admin", None)
    held = getattr(admin, "_repository", None)
    return held if isinstance(held, AdminConfigRepository) else None


class CoverageConnections:
    """``LabelConnectionSource`` over the PRP-117 coverage plane (``app.state.estate_coverage``)."""

    def __init__(self, request: Request) -> None:
        self._request = request

    async def connections(self, scope: IdentityScope) -> Sequence[SystemConnection]:
        from neurosphere_api.admin.sources.coverage.service import (
            STATE_ATTRIBUTE as COVERAGE,
        )
        from neurosphere_api.admin.sources.coverage.service import (
            CoveragePlane,
            read_coverage,
        )

        plane = getattr(self._request.app.state, COVERAGE, None)
        if not isinstance(plane, CoveragePlane):
            return ()
        page = await read_coverage(plane, str(scope.customer_id))
        best: dict[str, SystemConnection] = {}
        for entry in page.items:
            if entry.connector_kind not in _SYSTEMS:
                continue
            conn = SystemConnection(
                system=entry.connector_kind,
                configured=entry.config_id is not None and entry.state not in _NOT_CONFIGURED,
                run_state=entry.state,
                last_success=entry.last_success_at,
                reason=entry.reason,
            )
            current = best.get(entry.connector_kind)
            if current is None or (conn.configured and not current.configured):
                best[entry.connector_kind] = conn
        return tuple(best.values())


def label_resolver(request: Request) -> LabelResolver | None:
    """The resolver the access engine holds; ``None`` when no store is wired (labels off)."""
    repo = label_repository(request)
    if repo is None:
        return None
    return LabelResolver(LabelMappingStore(repo), CoverageConnections(request))


def _refusal(exc: BaseException) -> str:
    if isinstance(exc, NeuroSphereError):
        reason = getattr(exc, "reason", None)
        return reason if isinstance(reason, str) and reason else exc.code
    return "error"


def _domains(scope: IdentityScope, permission: Permission, now: datetime) -> frozenset[str]:
    return domains_with_permission(scope, permission, now=now) & frozenset(scope.allowed_domains)


def _view(doc: AdminConfigDocument) -> MappingView:
    body = doc.body
    assert isinstance(body, LabelMapping)
    return MappingView(
        mapping_id=body.mapping_id,
        domain_id=body.domain_id.root,
        system=body.system,
        version=doc.version.root,
        etag=doc.etag.root,
        entries=[
            MappingEntryBody.model_validate(
                {
                    "label_kind": e.label_kind,
                    "label_id": e.label_id,
                    "sensitivity_categories": [
                        str(getattr(c, "root", c)) for c in e.sensitivity_categories
                    ],
                    "classification": getattr(e.classification, "root", e.classification),
                }
            )
            for e in body.entries
        ],
        updated_at=str(getattr(doc.updated_at, "root", doc.updated_at)),
    )


class LabelAdminService:
    def __init__(
        self,
        store: AdminConfigRepository | None,
        catalog: CatalogRepository,
        audit: AuditRepository,
        clock: Clock,
        connections: CoverageConnections,
    ) -> None:
        self._store = store
        self._catalog = catalog
        self._audit = audit
        self._clock = clock
        self._connections = connections

    def _need_store(self) -> AdminConfigRepository:
        if self._store is None:
            raise DependencyTransientError(
                "label configuration is not available", reason="labels_unconfigured"
            )
        return self._store

    def _readable(self, scope: IdentityScope, domain: str) -> None:
        if domain not in _domains(scope, Permission.DATA_READ, self._clock()):
            raise NotFoundError("the domain was not found", reason="domain_not_found")

    # -- reads ------------------------------------------------------------------------------

    async def mappings(self, scope: IdentityScope, domain: str) -> list[MappingView]:
        self._readable(scope, domain)
        docs = await LabelMappingStore(self._need_store()).documents(
            str(scope.customer_id), frozenset({domain})
        )
        return [_view(d) for d in docs]

    async def _assets(
        self, scope: IdentityScope, domain: str
    ) -> tuple[list[GroundingSource], bool]:
        page = await self._catalog.list_entities(
            scope,
            EntityFilter(entity_types=["grounding_source"], domain_ids=[domain]),
            PageRequest(page_size=MAX_SCAN),
        )
        assets = [e for e in page.items if isinstance(e, GroundingSource)]
        return assets, page.next_cursor is not None

    async def unmapped(self, scope: IdentityScope, domain: str) -> tuple[list[UnmappedLabel], bool]:
        """Labels on the domain's assets that no mapping of the domain covers."""
        self._readable(scope, domain)
        docs = await LabelMappingStore(self._need_store()).documents(
            str(scope.customer_id), frozenset({domain})
        )
        mapped = {
            label_key(m.body.system, e.label_kind, e.label_id)
            for m in docs
            if isinstance(m.body, LabelMapping)
            for e in m.body.entries
        }
        assets, truncated = await self._assets(scope, domain)
        counts: Counter[str] = Counter()
        names: dict[str, tuple[str, str, str, str]] = {}
        for asset in assets:
            for label in asset.external_labels or []:
                key = label_key(
                    label.system,
                    str(getattr(label.label_kind, "root", label.label_kind)),
                    label.label_id,
                )
                if key in mapped:
                    continue
                counts[key] += 1
                names.setdefault(
                    key,
                    (
                        str(label.system),
                        str(getattr(label.label_kind, "root", label.label_kind)),
                        label.label_id,
                        str(getattr(label.label_name, "root", label.label_name)),
                    ),
                )
        items = [
            UnmappedLabel(system=s, label_kind=k, label_id=i, label_name=n, assets=counts[key])
            for key, (s, k, i, n) in sorted(names.items())
        ]
        return items, truncated

    async def status(self, scope: IdentityScope, domain: str) -> StatusResponse:
        self._readable(scope, domain)
        assets, truncated = await self._assets(scope, domain)
        degraded = False
        try:
            resolver = LabelResolver(LabelMappingStore(self._need_store()), self._connections)
            prepared = await resolver.prepare(scope)
            degraded = prepared.degraded
            effective = [await prepared.effective(a) for a in assets]
            coverage: LabelCoverage = build_coverage(
                assets, effective, prepared.connections, str(scope.cloud)
            )
        except DependencyTransientError:
            degraded = True
            coverage = build_coverage(assets, (), (), str(scope.cloud))
        systems = [
            s.model_copy(update={"state": "partial", "reason": "labels_unavailable"})
            if degraded and s.state == "connected"
            else s
            for s in coverage.systems
        ]
        overall = LabelCoverage(systems=tuple(systems)).state
        return StatusResponse(
            state=overall,
            systems=[
                SystemStatus(
                    system=s.system,
                    state=s.state,
                    reason=s.reason,
                    assets_matched=s.assets_matched,
                    assets_in_scope=s.assets_in_scope,
                    unmapped_labels=s.unmapped_labels,
                    last_success=s.last_success,
                    limitations=list(s.limitations),
                    end_of_support=s.end_of_support,
                )
                for s in systems
            ],
            truncated=truncated,
        )

    # -- the one write ----------------------------------------------------------------------

    async def _deny(
        self, scope: IdentityScope, exc: NeuroSphereError, *, correlation_id: str
    ) -> None:
        ctx = AuditContext.from_scope(
            scope,
            correlation_id=correlation_id,
            operation=MAPPING_REPLACE_OPERATION,
            channel="rest",
        )
        await self._audit.append(
            admin_config_chain_id(str(scope.customer_id)),
            build_denied(ctx, code=exc.code, reason=_refusal(exc)),
        )

    def _check_curatable(self, scope: IdentityScope, domain: str) -> None:
        if domain not in _domains(scope, Permission.CATALOG_CURATE, self._clock()):
            raise ForbiddenError(
                "the domain is not curatable by the caller", reason="domain_not_curatable"
            )

    async def replace(
        self,
        scope: IdentityScope,
        domain: str,
        mapping_id: str,
        body: MappingPut,
        *,
        if_match: str | None,
        actor: str,
        correlation_id: str,
    ) -> tuple[MappingView, bool]:
        """Create (no ``If-Match``, none stored) or replace (``If-Match`` = stored ETag).

        Returns the stored view and whether it was created.
        """
        try:
            self._check_curatable(scope, domain)
            store = self._need_store()
            customer = str(scope.customer_id)
            current = await store.get(customer, LABEL_MAPPING_KIND, mapping_id)
            if current is not None and not isinstance(current.body, LabelMapping):
                current = None
            if current is not None and isinstance(current.body, LabelMapping):
                if current.body.domain_id.root != domain:
                    raise NotFoundError("no such mapping", reason="mapping_not_found")
                if if_match is None:
                    raise InvalidSchemaError(
                        "If-Match is required to replace a mapping",
                        errors=[ValidationIssue("/headers/If-Match", "required")],
                        reason="precondition_required",
                    )
            elif if_match is not None:
                raise NotFoundError("no such mapping", reason="mapping_not_found")
        except (ForbiddenError, NotFoundError, InvalidSchemaError) as exc:
            await self._deny(scope, exc, correlation_id=correlation_id)
            raise
        document: dict[str, Any] = {
            "schema_version": "1.0.0",
            "mapping_id": mapping_id,
            "cloud": str(scope.cloud),
            "customer_id": customer,
            "domain_id": domain,
            "system": body.system,
            "entries": [e.model_dump(mode="json") for e in body.entries],
            "version": 1
            if current is None or not isinstance(current.body, LabelMapping)
            else current.body.version + 1,
        }
        ctx = AuditContext.from_scope(
            scope,
            correlation_id=correlation_id,
            operation=MAPPING_REPLACE_OPERATION,
            channel="rest",
        )
        canonical = f"{scope.cloud}:{customer}:admin:label-mapping:{mapping_id}"
        subject = make_subject(canonical, "label_mapping")

        async def mutate() -> tuple[AdminConfigDocument, bool]:
            self._check_curatable(scope, domain)  # recheck at execution
            if current is None:
                return await store.create(
                    customer, LABEL_MAPPING_KIND, mapping_id, document, updated_by=actor
                ), True
            assert if_match is not None
            return await store.replace(
                customer,
                LABEL_MAPPING_KIND,
                mapping_id,
                document,
                if_match=if_match,
                updated_by=actor,
            ), False

        def succeeded(result: tuple[AdminConfigDocument, bool]) -> AuditDraft:
            doc, created = result
            return build_after(
                ctx,
                make_subject(
                    canonical,
                    "label_mapping",
                    target_version=doc.etag.root,
                    state={
                        "mapping_id": mapping_id,
                        "domain_id": domain,
                        "system": body.system,
                        "entries": len(body.entries),
                        "version": doc.version.root,
                        "created": created,
                    },
                ),
                result="succeeded",
                verified=True,
                detail="label_mapping_written",
            )

        def failed(exc: BaseException) -> AuditDraft:
            return build_after(ctx, subject, result="failed", verified=False, detail=_refusal(exc))

        doc, created = await run_audited_mutation(
            self._audit,
            admin_config_chain_id(customer),
            before=build_before(ctx, subject),
            mutate=mutate,
            after=succeeded,
            on_error=failed,
        )
        return _view(doc), created
