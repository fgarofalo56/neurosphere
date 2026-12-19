"""Lineage export routes (PRP-121 item 5), mounted at ``/api/v1/catalog/lineage-export``
(deprecated alias ``/catalog/lineage-export``).

* GET  ``/domains/{domain}/preview?target_system=&include_inferred=``: ``data.read`` on the path
  domain, audited read ``catalog.lineage_export_preview``
* POST ``/domains/{domain}/drafts``: ``action.propose`` on the path domain, audited
  ``catalog.lineage_export_draft``; drafts a ``lineage_push`` intent through ``ActionApi.draft``

The export is built server-side from the caller's own scope (``build_export``: presented
``reads``/``writes`` edges, hidden edges never, ``inferred`` only on request, at most 500 edges,
deterministic ``export_id``); the body names only the target system. ``lineage_push`` is a
governed-route kind, so the generic, chat and MCP draft paths are refused and only this route
compiles its diff. The intent then follows the one executor path: validate, confirm (the hash
binds the export digest), approval by someone other than the requester (pinned), permission
recheck, audit before and after, apply, verify by read-back, rollback.

Without a registered write connector the intent is advisory and nothing is written anywhere; the
preview says "push-back not available" with the reason.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.actions.targets import UNITY_LINEAGE_CONNECTOR, resolve_write_targets
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.catalog.lineage_export import (
    LINEAGE_PUSH_KIND,
    TARGET_ENTITY_TYPES,
    ExportBuild,
    build_export,
    export_diff,
    plan_for,
)
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions.dependencies import ActionPlane, get_action_plane
from neurosphere_api.actions.models import ActionView, DraftIntentBody
from neurosphere_api.actions.service import ActionApi
from neurosphere_api.authz import domain_from_path
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.catalog.curation.service import Clock
from neurosphere_api.catalog.dependencies import get_clock, get_repository
from neurosphere_api.catalog.lineage_export.models import (
    LineageDraftBody,
    LineageExportPreview,
    PlannedName,
    PreviewEdge,
    PushAvailability,
    TargetSystem,
)
from neurosphere_api.deprecation import register_with_alias
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = [
    "ALIAS_PREFIX",
    "DRAFT_OPERATION",
    "EXPORT_EMPTY",
    "PREFIX",
    "PREVIEW_OPERATION",
    "availability",
    "build_router",
    "register",
]

PREFIX: Final = "/api/v1/catalog/lineage-export"
ALIAS_PREFIX: Final = "/catalog/lineage-export"
PREVIEW_OPERATION: Final = "catalog.lineage_export_preview"
DRAFT_OPERATION: Final = "catalog.lineage_export_draft"
EXPORT_EMPTY: Final = "lineage_export_empty"
_WRITE_TARGETS: Final = "write_targets"

_DOMAIN = domain_from_path("domain")
PreviewAudit = Annotated[
    ReadAudit, Depends(audited_read(Permission.DATA_READ, PREVIEW_OPERATION, _DOMAIN))
]
DraftAudit = Annotated[
    ReadAudit, Depends(audited_read(Permission.ACTION_PROPOSE, DRAFT_OPERATION, _DOMAIN))
]
Repository = Annotated[CatalogRepository, Depends(get_repository)]
ClockDep = Annotated[Clock, Depends(get_clock)]
Actions = Annotated[ActionPlane, Depends(get_action_plane)]
DomainPath = Annotated[str, Path(min_length=1, max_length=512)]

_PREVIEW_DESCRIPTION: Final = (
    "What a lineage push for one domain would write: NeuroSphere's agent-to-data `reads` and "
    "`writes` edges whose grounding source has a reference in the target system, the objects the "
    "push would create (by name), skipped edge counts and whether push-back is available here. "
    "Only `asserted` and `curated` edges unless `include_inferred`; hidden edges never. Needs "
    "`data.read` on the path domain. Nothing is written."
)
_DRAFT_DESCRIPTION: Final = (
    "Draft a `lineage_push` action intent whose diff is the export the preview shows. The intent "
    "needs approval by someone other than the requester, and the confirmation binds the export "
    "digest. Where no write connector is registered the intent is advisory and nothing is "
    "written. Needs `action.propose` on the path domain; scope keys in the body are ignored."
)


def _registered(request: Request, domain: str) -> bool:
    targets = getattr(request.app.state, _WRITE_TARGETS, None)
    if targets is None:
        return False
    try:
        found = resolve_write_targets(targets, LINEAGE_PUSH_KIND, target_key=domain)
    except (TypeError, AttributeError):
        return False
    return UNITY_LINEAGE_CONNECTOR in found


def availability(
    request: Request, system: TargetSystem, cloud: str, domain: str
) -> PushAvailability:
    """``available`` only when the Unity connector is registered in a Commercial deployment."""
    # Lazy: the worker settings module is imported only when the route runs.
    from neurosphere_workers.actions.lineage_push import (
        LINEAGE_PUSH_DISABLED,
        load_lineage_push_settings,
        unavailable_reason,
    )

    if system == "unity_catalog" and cloud == "commercial" and _registered(request, domain):
        return PushAvailability(system=system, available=True)
    try:
        settings = load_lineage_push_settings()
    except ValueError:
        return PushAvailability(system=system, available=False, reason=LINEAGE_PUSH_DISABLED)
    reason = unavailable_reason(system, cloud=cloud, settings=settings)
    return PushAvailability(system=system, available=False, reason=reason or LINEAGE_PUSH_DISABLED)


def _preview(
    domain: str,
    system: TargetSystem,
    include_inferred: bool,
    built: ExportBuild,
    available: PushAvailability,
) -> LineageExportPreview:
    export = built.export
    edges = [
        PreviewEdge(
            source_id=e.source_id,
            target_id=e.target_id,
            relation_type=e.relation_type,
            external_target_ref=e.external_target_ref.root,
            status=e.status.root,
            evidence_count=len(e.evidence_ids or ()),
        )
        for e in (export.edges if export is not None else [])
    ]
    planned = [
        PlannedName(kind=p.kind, name=p.name)
        for p in (plan_for(export) if export is not None else ())
    ]
    return LineageExportPreview(
        domain_id=domain,
        target_system=system,
        include_inferred=include_inferred,
        export_id=export.export_id if export is not None else None,
        digest=built.digest,
        edges=edges,
        planned=planned,
        skipped=dict(built.skipped),
        truncated=built.truncated,
        availability=available,
    )


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


async def _build(
    repository: CatalogRepository,
    scope: IdentityScope,
    domain: str,
    system: TargetSystem,
    include_inferred: bool,
    clock: Clock,
) -> ExportBuild:
    return await build_export(
        repository, scope, domain, system, now=clock(), include_inferred=include_inferred
    )


def build_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.get(
        "/domains/{domain}/preview",
        response_model=LineageExportPreview,
        summary="Preview a lineage push",
        description=_PREVIEW_DESCRIPTION,
    )
    async def preview_lineage_export(
        request: Request,
        domain: DomainPath,
        audit: PreviewAudit,
        repository: Repository,
        clock: ClockDep,
        target_system: Annotated[TargetSystem, Query()],
        include_inferred: Annotated[bool, Query()] = False,
    ) -> LineageExportPreview:
        scope = audit.scope
        built = await _build(repository, scope, domain, target_system, include_inferred, clock)
        available = availability(request, target_system, scope.cloud, domain)
        result = _preview(domain, target_system, include_inferred, built, available)
        await audit.allowed([domain], len(result.edges))
        return result

    @router.post(
        "/domains/{domain}/drafts",
        response_model=ActionView,
        summary="Draft a lineage push",
        description=_DRAFT_DESCRIPTION,
    )
    async def draft_lineage_push(
        request: Request,
        response: Response,
        domain: DomainPath,
        body: LineageDraftBody,
        audit: DraftAudit,
        repository: Repository,
        clock: ClockDep,
        plane: Actions,
    ) -> ActionView:
        # The id helpers live in core: API modules never import the connector apply path.
        from neurosphere_core.catalog.lineage_export.ids import (
            lineage_target_id,
            lineage_target_version,
        )

        scope = audit.scope
        built = await _build(
            repository, scope, domain, body.target_system, body.include_inferred, clock
        )
        export = built.export
        if export is None or built.digest is None:
            raise InvalidSchemaError(
                "no exportable lineage edge in this domain for the target system",
                reason=EXPORT_EMPTY,
            )
        target = TargetRef(
            canonical_id=lineage_target_id(scope.cloud, scope.customer_id, export.export_id),
            entity_type=TARGET_ENTITY_TYPES[body.target_system],
        )
        draft = DraftIntentBody(
            action_kind=LINEAGE_PUSH_KIND,
            target=target,
            target_version=lineage_target_version(built.digest),
            proposed_diff=export_diff(export),
            idempotency_key=body.idempotency_key,
            channel=body.channel,
        )
        view, created = await ActionApi(plane).draft(
            scope, domain, draft, _correlation(request), governed_route=True
        )
        await audit.allowed([domain], len(export.edges))
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return view

    return router


def register(registry: RouterRegistry) -> None:
    register_with_alias(registry, build_router(), prefix=PREFIX, alias_prefix=ALIAS_PREFIX)
