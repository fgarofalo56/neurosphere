"""AI system register routes (PRP-127 item 4), mounted at ``/api/v1/risk``.

| Method | Path                                                               | Permission    |
|--------|--------------------------------------------------------------------|---------------|
| GET    | ``/questionnaires/{template_id}``                                  | ``risk.read`` |
| GET    | ``/domains/{domain}/systems``                                      | ``risk.read`` |
| POST   | ``/domains/{domain}/systems``                                      | ``risk.manage`` |
| GET    | ``/domains/{domain}/systems/{system_id}``                          | ``risk.read`` |
| PUT    | ``/domains/{domain}/systems/{system_id}`` (``If-Match``)           | ``risk.manage`` |
| POST   | ``/domains/{domain}/systems/{system_id}/register`` (``If-Match``)  | ``risk.manage`` |
| POST   | ``/domains/{domain}/systems/{system_id}/retire`` (``If-Match``)    | ``risk.manage`` |
| GET    | ``/domains/{domain}/systems/{system_id}/determinations``           | ``risk.read`` |
| POST   | ``.../determinations`` (``If-Match``: the system's ETag)           | ``risk.manage`` |
| GET    | ``/domains/{domain}/systems/{system_id}/assessments``              | ``risk.read`` |
| POST   | ``/domains/{domain}/systems/{system_id}/assessments``              | ``risk.manage`` |
| GET    | ``.../assessments/{assessment_id}/versions/{version}``             | ``risk.read`` |
| PUT    | ``.../assessments/{assessment_id}/versions/{version}`` (``If-Match``) | ``risk.manage`` |
| POST   | ``.../versions/{version}/submit`` (``If-Match``)                     | ``risk.manage`` |
| GET    | ``/domains/{domain}/systems/{system_id}/related-controls`` (PRP-128) | ``risk.read`` |

Every route takes the customer from the server-derived scope; the path ``{domain}`` is the
authorization target (403 outside the scope, recorded by ``require``). The service re-checks the
permission at execution time. A record id that is not in the path domain is 404 with a recorded
denial. Every mutation is audited before and after, and every replace needs ``If-Match`` (a
missing header is 422 ``precondition_required``, a stale one 409 ``stale_version``). Allowed reads
append one allowed-read record (``audited_read``) naming the domain and the result count only.

The records are the customer's own: a tier is shown as recorded by a person on a date, never as a
property of the system. ``GET /domains/{domain}/systems`` answers 200 with ``available: false``
and a reason code when the register is not configured.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from neurosphere_core.auth.scope import Permission
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError, NotFoundError
from neurosphere_core.risk import (
    AssessmentSectionInput,
    DeterminationInput,
    RiskRegisterService,
    StoredSystem,
    SystemInput,
)
from neurosphere_core.risk.models import PRECONDITION_REQUIRED
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz import domain_from_path, require
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.risk.models import (
    AssessmentCreateBody,
    AssessmentDraftBody,
    AssessmentList,
    AssessmentView,
    DeterminationBody,
    DeterminationList,
    DeterminationView,
    QuestionnaireView,
    QuestionView,
    SectionBody,
    SubmitView,
    SystemBody,
    SystemDetailView,
    SystemList,
    SystemUpdateBody,
    SystemView,
    assessment_view,
    determination_view,
    system_view,
)
from neurosphere_api.risk.plane import OFF_REASON_ATTRIBUTE, STATE_ATTRIBUTE, RiskPlane
from neurosphere_api.risk.related_controls import add_related_controls
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/risk"
TIERS: Final = ("prohibited", "high", "limited", "minimal", "not_determined")

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
SlugPath = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
VersionPath = Annotated[int, Path(ge=1, le=10000)]
IfMatch = Annotated[str | None, Header(alias="If-Match", min_length=1, max_length=300)]
Limit = Annotated[int, Query(ge=1, le=200)]

ReaderScope = Annotated[IdentityScope, Depends(require(Permission.RISK_READ))]
ManageScope = Annotated[
    IdentityScope, Depends(require(Permission.RISK_MANAGE, domain_from_path("domain")))
]


def _read(operation: str) -> object:
    return Depends(audited_read(Permission.RISK_READ, operation, domain_from_path("domain")))


SystemListAudit = Annotated[ReadAudit, _read("risk.system_list")]
SystemReadAudit = Annotated[ReadAudit, _read("risk.system_read")]
DeterminationAudit = Annotated[ReadAudit, _read("risk.determination_list")]
AssessmentListAudit = Annotated[ReadAudit, _read("risk.assessment_list")]
AssessmentReadAudit = Annotated[ReadAudit, _read("risk.assessment_read")]


def _plane(request: Request) -> RiskPlane | None:
    plane = getattr(request.app.state, STATE_ATTRIBUTE, None)
    return plane if isinstance(plane, RiskPlane) else None


def _service(request: Request) -> RiskRegisterService:
    plane = _plane(request)
    if plane is None:
        raise DependencyTransientError(
            "the AI system register is not configured", reason="risk_register_unconfigured"
        )
    return plane.service


Service = Annotated[RiskRegisterService, Depends(_service)]


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


def _if_match(value: str | None) -> str:
    if value is None or not value.strip():
        raise InvalidSchemaError(
            "this change needs If-Match with the current ETag", reason=PRECONDITION_REQUIRED
        )
    return value


def _etag(response: Response, etag: str) -> None:
    response.headers["ETag"] = etag


def _system_input(body: SystemUpdateBody, ai_system_id: str) -> SystemInput:
    return SystemInput(
        ai_system_id=ai_system_id,
        display_name=body.display_name,
        member_ids=tuple(body.member_ids),
        owner_ids=tuple(body.owner_ids),
        intended_use=body.intended_use,
    )


def _sections(sections: list[SectionBody]) -> list[AssessmentSectionInput]:
    return [
        AssessmentSectionInput(s.section_id, s.narrative, tuple(s.control_ids)) for s in sections
    ]


async def _detail(
    service: RiskRegisterService, scope: IdentityScope, domain: str, stored: StoredSystem
) -> SystemDetailView:
    """The system plus its CURRENT determination (who recorded which tier, and when)."""
    current = None
    current_id = stored.system.current_determination_id
    if current_id is not None:
        found = await service.stores.determinations.get(scope.customer_id, domain, current_id)
        current = None if found is None else determination_view(found)
    return SystemDetailView(**system_view(stored).model_dump(), current_determination=current)


def build_router() -> APIRouter:
    router = APIRouter(tags=["risk"])

    @router.get("/questionnaires/{template_id}", response_model=QuestionnaireView)
    async def get_questionnaire(
        template_id: SlugPath, _scope: ReaderScope, request: Request
    ) -> QuestionnaireView:
        from neurosphere_core.risk import shipped_templates

        plane = _plane(request)
        templates = plane.service.templates if plane is not None else shipped_templates()
        template = templates.questionnaire(template_id)
        if template is None:
            raise NotFoundError("unknown questionnaire", reason="questionnaire_not_found")
        return QuestionnaireView(
            template_id=template.template_id,
            version=template.version,
            framework=template.framework,
            title=template.title,
            questions=[
                QuestionView(
                    question_id=q.question_id, topic=q.topic, text=q.text, required=q.required
                )
                for q in template.questions
            ],
            tiers=list(TIERS),
        )

    @router.get("/domains/{domain}/systems", response_model=SystemList)
    async def list_systems(
        request: Request, domain: DomainPath, audit: SystemListAudit, limit: Limit = 50
    ) -> SystemList:
        plane = _plane(request)
        if plane is None:
            reason = getattr(request.app.state, OFF_REASON_ATTRIBUTE, None)
            await audit.allowed([domain], 0)
            return SystemList(
                available=False,
                unavailable_reason=reason or "risk_register_unconfigured",
                items=[],
                truncated=False,
            )
        found = await plane.service.list_systems(
            audit.scope, domain, limit=limit, correlation_id=_correlation(request)
        )
        await audit.allowed([domain], len(found))
        items = [await _detail(plane.service, audit.scope, domain, s) for s in found]
        return SystemList(available=True, items=items, truncated=len(found) >= limit)

    @router.post(
        "/domains/{domain}/systems", response_model=SystemView, status_code=status.HTTP_201_CREATED
    )
    async def create_system(
        request: Request,
        response: Response,
        domain: DomainPath,
        body: SystemBody,
        scope: ManageScope,
        service: Service,
    ) -> SystemView:
        stored = await service.create_system(
            scope,
            domain,
            _system_input(body, body.ai_system_id),
            correlation_id=_correlation(request),
        )
        view = system_view(stored)
        _etag(response, view.etag)
        return view

    @router.get("/domains/{domain}/systems/{system_id}", response_model=SystemDetailView)
    async def get_system(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        audit: SystemReadAudit,
        service: Service,
    ) -> SystemDetailView:
        correlation = _correlation(request)
        stored = await service.get_system(
            audit.scope, domain, system_id, correlation_id=correlation
        )
        detail = await _detail(service, audit.scope, domain, stored)
        await audit.allowed([domain], 1)
        _etag(response, detail.etag)
        return detail

    @router.put("/domains/{domain}/systems/{system_id}", response_model=SystemView)
    async def update_system(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        body: SystemUpdateBody,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> SystemView:
        stored = await service.update_system(
            scope,
            domain,
            system_id,
            _system_input(body, system_id),
            if_match=_if_match(if_match),
            correlation_id=_correlation(request),
        )
        view = system_view(stored)
        _etag(response, view.etag)
        return view

    @router.post("/domains/{domain}/systems/{system_id}/register", response_model=SystemView)
    async def register_system(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> SystemView:
        stored = await service.register_system(
            scope,
            domain,
            system_id,
            if_match=_if_match(if_match),
            correlation_id=_correlation(request),
        )
        view = system_view(stored)
        _etag(response, view.etag)
        return view

    @router.post("/domains/{domain}/systems/{system_id}/retire", response_model=SystemView)
    async def retire_system(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> SystemView:
        stored = await service.retire_system(
            scope,
            domain,
            system_id,
            if_match=_if_match(if_match),
            correlation_id=_correlation(request),
        )
        view = system_view(stored)
        _etag(response, view.etag)
        return view

    @router.get(
        "/domains/{domain}/systems/{system_id}/determinations", response_model=DeterminationList
    )
    async def list_determinations(
        request: Request,
        domain: DomainPath,
        system_id: SlugPath,
        audit: DeterminationAudit,
        service: Service,
        limit: Limit = 50,
    ) -> DeterminationList:
        found = await service.list_determinations(
            audit.scope, domain, system_id, limit=limit, correlation_id=_correlation(request)
        )
        await audit.allowed([domain], len(found))
        return DeterminationList(
            items=[determination_view(d) for d in found], truncated=len(found) >= limit
        )

    @router.post(
        "/domains/{domain}/systems/{system_id}/determinations",
        response_model=DeterminationView,
        status_code=status.HTTP_201_CREATED,
    )
    async def record_determination(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        body: DeterminationBody,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> DeterminationView:
        made, system = await service.record_determination(
            scope,
            domain,
            system_id,
            DeterminationInput(
                tier=body.tier,
                answers=tuple(a.model_dump() for a in body.answers),
                questionnaire_id=body.questionnaire_id,
                questionnaire_version=body.questionnaire_version,
                framework=body.framework,
            ),
            if_match=_if_match(if_match),
            correlation_id=_correlation(request),
        )
        # The new ETag is the SYSTEM's (its current determination moved).
        _etag(response, system_view(system).etag)
        return determination_view(made)

    @router.get("/domains/{domain}/systems/{system_id}/assessments", response_model=AssessmentList)
    async def list_assessments(
        request: Request,
        domain: DomainPath,
        system_id: SlugPath,
        audit: AssessmentListAudit,
        service: Service,
        limit: Limit = 100,
    ) -> AssessmentList:
        found = await service.list_assessments(
            audit.scope, domain, system_id, limit=limit, correlation_id=_correlation(request)
        )
        await audit.allowed([domain], len(found))
        return AssessmentList(
            items=[assessment_view(a) for a in found], truncated=len(found) >= limit
        )

    @router.post(
        "/domains/{domain}/systems/{system_id}/assessments",
        response_model=AssessmentView,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_assessment(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        body: AssessmentCreateBody,
        scope: ManageScope,
        service: Service,
    ) -> AssessmentView:
        stored = await service.create_assessment(
            scope,
            domain,
            system_id,
            _sections(body.sections),
            template_id=body.template_id,
            correlation_id=_correlation(request),
        )
        view = assessment_view(stored)
        _etag(response, view.etag)
        return view

    version_path = "/domains/{domain}/systems/{system_id}/assessments/{assessment_id}/versions"

    @router.get(version_path + "/{version}", response_model=AssessmentView)
    async def get_assessment_version(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        assessment_id: SlugPath,
        version: VersionPath,
        audit: AssessmentReadAudit,
        service: Service,
    ) -> AssessmentView:
        await _same_system(service, audit.scope, domain, system_id, assessment_id, request)
        stored = await service.get_assessment_version(
            audit.scope, domain, assessment_id, version, correlation_id=_correlation(request)
        )
        await audit.allowed([domain], 1)
        view = assessment_view(stored)
        _etag(response, view.etag)
        return view

    @router.put(version_path + "/{version}", response_model=AssessmentView)
    async def save_draft(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        assessment_id: SlugPath,
        version: VersionPath,
        body: AssessmentDraftBody,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> AssessmentView:
        await _same_system(service, scope, domain, system_id, assessment_id, request)
        stored = await service.save_draft(
            scope,
            domain,
            assessment_id,
            version,
            _sections(body.sections),
            if_match=_if_match(if_match),
            correlation_id=_correlation(request),
        )
        view = assessment_view(stored)
        _etag(response, view.etag)
        return view

    @router.post(version_path + "/{version}/submit", response_model=SubmitView)
    async def submit(
        request: Request,
        response: Response,
        domain: DomainPath,
        system_id: SlugPath,
        assessment_id: SlugPath,
        version: VersionPath,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> SubmitView:
        await _same_system(service, scope, domain, system_id, assessment_id, request)
        stored, item = await service.submit(
            scope,
            domain,
            assessment_id,
            version,
            if_match=_if_match(if_match),
            correlation_id=_correlation(request),
        )
        view = assessment_view(stored)
        _etag(response, view.etag)
        return SubmitView(assessment=view, review_item_id=item.item_id)

    add_related_controls(router)  # PRP-128 item 6
    return router


async def _same_system(
    service: RiskRegisterService,
    scope: IdentityScope,
    domain: str,
    system_id: str,
    assessment_id: str,
    request: Request,
) -> None:
    """The assessment must belong to the path's system (else 404 with a recorded denial)."""
    await service.require_assessment_of(
        scope, domain, system_id, assessment_id, correlation_id=_correlation(request)
    )


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
