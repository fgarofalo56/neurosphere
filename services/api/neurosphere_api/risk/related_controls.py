"""Related controls for a registered AI system (PRP-128 item 6), under ``/api/v1/risk``.

| Method | Path                                                         | Permission    |
|--------|--------------------------------------------------------------|---------------|
| GET    | ``/domains/{domain}/systems/{system_id}/related-controls``   | ``risk.read`` |

Returns the library controls the tier-to-controls table lists for the tier a person recorded for
the system (its current determination), with the table's fixed statement attached: controls a
customer may review, never an obligation or a determination. Same authorization as the other
register reads: ``risk.read`` on the path domain (403 outside the scope, recorded), the system is
looked up through the service with the caller's scope (a foreign id is 404 with a recorded
denial), and an allowed read appends one allowed-read record naming the domain and the count.

Which tables are read: a determination made against a framework that has a table reads that
table; one made with the product's own questionnaire (framework ``internal``) reads every table
that has a row for the recorded tier token. No tier recorded, a tier with no row, or a framework
with no table answers 200 with an empty list and a reason code.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Request
from neurosphere_core.auth.scope import Permission
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.risk import RiskRegisterService
from pydantic import BaseModel

from neurosphere_api.authz import domain_from_path
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.risk.plane import STATE_ATTRIBUTE, RiskPlane

__all__ = [
    "NO_ROW_FOR_TIER",
    "NO_TABLE_FOR_FRAMEWORK",
    "NO_TIER_RECORDED",
    "RelatedControlView",
    "RelatedControlsView",
    "add_related_controls",
]

NO_TIER_RECORDED: Final = "no_tier_recorded"
NO_ROW_FOR_TIER: Final = "no_row_for_tier"
NO_TABLE_FOR_FRAMEWORK: Final = "no_table_for_framework"
_OWN_QUESTIONNAIRE: Final = "internal"

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
SlugPath = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
RelatedAudit = Annotated[
    ReadAudit,
    Depends(
        audited_read(Permission.RISK_READ, "risk.related_controls", domain_from_path("domain"))
    ),
]


class RelatedControlView(BaseModel):
    control_id: str
    framework_id: str
    label: str
    source_url: str
    source_term: str


class RelatedControlsView(BaseModel):
    """The recorded tier (as recorded, by whom and when) and the controls the table lists for it."""

    ai_system_id: str
    statement: str
    framework: str | None
    tier: str | None
    determined_by: str | None
    determined_at: str | None
    reason: str | None
    controls: list[RelatedControlView]


def _service(request: Request) -> RiskRegisterService:
    plane = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(plane, RiskPlane):
        raise DependencyTransientError(
            "the AI system register is not configured", reason="risk_register_unconfigured"
        )
    return plane.service


Service = Annotated[RiskRegisterService, Depends(_service)]


def _related(framework: str, tier: str) -> tuple[str | None, list[RelatedControlView]]:
    # Lazy: the library and table are read only when this route is called.
    from neurosphere_core.compliance import load_library
    from neurosphere_core.compliance.tier_map import load_tier_map

    try:
        library = load_library()
        table = load_tier_map(library)
    except Exception:
        raise DependencyTransientError(
            "compliance library is unavailable", reason="compliance_library_unavailable"
        ) from None
    if framework == _OWN_QUESTIONNAIRE:
        frameworks = table.frameworks()
    elif framework in table.frameworks():
        frameworks = (framework,)
    else:
        return NO_TABLE_FOR_FRAMEWORK, []
    items: list[RelatedControlView] = []
    for fid in frameworks:
        row = table.row(fid, tier)
        if row is None:
            continue
        for cid in row.control_ids:
            mapped = library.control(cid)
            if mapped is None:  # the loader already refused this; kept for the type checker
                continue
            items.append(
                RelatedControlView(
                    control_id=cid,
                    framework_id=fid,
                    label=mapped.control.title,
                    source_url=mapped.control.source_url,
                    source_term=row.source_term,
                )
            )
    return (None if items else NO_ROW_FOR_TIER), items


def add_related_controls(router: APIRouter) -> None:
    """Add the related-controls read to the register router (called by ``build_router``)."""

    @router.get(
        "/domains/{domain}/systems/{system_id}/related-controls",
        response_model=RelatedControlsView,
    )
    async def related_controls(
        request: Request,
        domain: DomainPath,
        system_id: SlugPath,
        audit: RelatedAudit,
        service: Service,
    ) -> RelatedControlsView:
        from neurosphere_core.compliance.tier_map import STATEMENT

        correlation = "corr-" + correlation_id_of(request.scope).replace("-", "")
        stored = await service.get_system(
            audit.scope, domain, system_id, correlation_id=correlation
        )
        current = None
        current_id = stored.system.current_determination_id
        if current_id is not None:
            current = await service.stores.determinations.get(
                audit.scope.customer_id, domain, current_id
            )
        if current is None:
            await audit.allowed([domain], 0)
            return RelatedControlsView(
                ai_system_id=system_id,
                statement=STATEMENT,
                framework=None,
                tier=None,
                determined_by=None,
                determined_at=None,
                reason=NO_TIER_RECORDED,
                controls=[],
            )
        d = current.determination
        reason, items = _related(d.framework, d.tier)
        await audit.allowed([domain], len(items))
        return RelatedControlsView(
            ai_system_id=system_id,
            statement=STATEMENT,
            framework=d.framework,
            tier=d.tier,
            determined_by=d.determined_by.root,
            determined_at=d.determined_at.root,
            reason=reason,
            controls=items,
        )
