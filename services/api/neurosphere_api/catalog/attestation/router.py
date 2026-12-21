"""Owner re-attestation campaign routes (PRP-130 item 5), at ``/api/v1/catalog/attestations``.

| Method | Path                                                       | Route gate            |
|--------|------------------------------------------------------------|-----------------------|
| GET    | ``/domains/{domain}/campaigns``                            | ``data.read``         |
| POST   | ``/domains/{domain}/campaigns``                            | ``attestation.manage``|
| GET    | ``/domains/{domain}/campaigns/{campaign_id}``              | ``data.read``         |
| POST   | ``.../campaigns/{campaign_id}/activate`` (``If-Match``)    | ``attestation.manage``|
| POST   | ``.../campaigns/{campaign_id}/close`` (``If-Match``)       | ``attestation.manage``|
| GET    | ``.../campaigns/{campaign_id}/evidence``                   | ``evidence.read``     |
| GET    | ``/domains/{domain}/obligations`` (``?mine=true``)         | ``data.read``         |
| GET    | ``/domains/{domain}/obligations/{attestation_id}``         | ``data.read``         |
| POST   | ``.../obligations/{attestation_id}/attest`` (``If-Match``) | ``data.read`` + owner |

The path ``{domain}`` is the authorization target (403 outside the scope, recorded by ``require``);
the service re-checks every permission at execution time. Who may ATTEST is not a role: it is
ownership of the subject, resolved server-side from the catalog with the caller's own scope (or
``catalog.curate`` for a group-owned one); the body can name no attestor. An id that is not in the
path domain is 404 ``attestation_not_found`` with a recorded denial, the same answer as a missing
one. Every change needs ``If-Match`` (missing: 422 ``precondition_required``; stale: 409). An
attested or waived record is sealed (409 ``attestation_sealed``). Allowed reads append one
allowed-read record naming the domain and a count only.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog.attestation import StoredObligation, attestation_canonical_id
from neurosphere_core.catalog.attestation.models import PRECONDITION_REQUIRED
from neurosphere_core.catalog.attestation.service import AttestationService, CampaignInput
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz import domain_from_path, require
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.catalog.attestation.models import (
    AttestBody,
    CampaignBody,
    CampaignList,
    CampaignView,
    EvidenceView,
    ObligationList,
    ObligationView,
    campaign_view,
    evidence_view,
    obligation_view,
)
from neurosphere_api.catalog.attestation.plane import OFF_REASON_ATTRIBUTE, STATE_ATTRIBUTE
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/catalog/attestations"
UNCONFIGURED: Final = "attestation_unconfigured"

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
CampaignPath = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
AttestationPath = Annotated[str, Path(pattern=r"^att-[0-9a-f]{32}$")]
IfMatch = Annotated[str | None, Header(alias="If-Match", min_length=1, max_length=300)]
Limit = Annotated[int, Query(ge=1, le=200)]
StatusQuery = Annotated[Literal["pending", "attested", "overdue", "waived"] | None, Query()]
CampaignStatusQuery = Annotated[Literal["draft", "active", "closed"] | None, Query()]
After = Annotated[str | None, Query(pattern=r"^att-[0-9a-f]{32}$")]


def _read(permission: Permission, operation: str) -> object:
    return Depends(audited_read(permission, operation, domain_from_path("domain")))


CampaignListAudit = Annotated[ReadAudit, _read(Permission.DATA_READ, "attestation.campaign_list")]
CampaignReadAudit = Annotated[ReadAudit, _read(Permission.DATA_READ, "attestation.campaign_read")]
ObligationListAudit = Annotated[ReadAudit, _read(Permission.DATA_READ, "attestation.list")]
ObligationReadAudit = Annotated[ReadAudit, _read(Permission.DATA_READ, "attestation.read")]
EvidenceAudit = Annotated[ReadAudit, _read(Permission.EVIDENCE_READ, "attestation.evidence_read")]
ManageScope = Annotated[
    IdentityScope,
    Depends(require(Permission.ATTESTATION_MANAGE, domain_from_path("domain"))),
]
AttestScope = Annotated[
    IdentityScope, Depends(require(Permission.DATA_READ, domain_from_path("domain")))
]


def _service(request: Request) -> AttestationService:
    service = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(service, AttestationService):
        raise DependencyTransientError("owner attestations are not configured", reason=UNCONFIGURED)
    return service


Service = Annotated[AttestationService, Depends(_service)]


def _off_reason(request: Request) -> str:
    return getattr(request.app.state, OFF_REASON_ATTRIBUTE, None) or UNCONFIGURED


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


def _if_match(value: str | None) -> str:
    if value is None or not value.strip():
        raise InvalidSchemaError(
            "this change needs If-Match with the current ETag", reason=PRECONDITION_REQUIRED
        )
    return value


def _caller(scope: IdentityScope) -> str:
    principal = scope.to_contract().principal.principal_id
    return str(getattr(principal, "root", principal))


def _view(scope: IdentityScope, stored: StoredObligation) -> ObligationView:
    return obligation_view(
        stored,
        canonical_id=attestation_canonical_id(
            scope.cloud, scope.customer_id, stored.obligation.attestation_id
        ),
        caller=_caller(scope),
    )


def build_router() -> APIRouter:
    router = APIRouter(tags=["attestation"])

    @router.get("/domains/{domain}/campaigns", response_model=CampaignList)
    async def list_campaigns(
        request: Request,
        domain: DomainPath,
        audit: CampaignListAudit,
        status_filter: Annotated[CampaignStatusQuery, Query(alias="status")] = None,
        limit: Limit = 50,
    ) -> CampaignList:
        service = getattr(request.app.state, STATE_ATTRIBUTE, None)
        if not isinstance(service, AttestationService):
            await audit.allowed([domain], 0)
            return CampaignList(
                available=False, unavailable_reason=_off_reason(request), items=[], truncated=False
            )
        found = await service.list_campaigns(
            audit.scope,
            domain,
            status=status_filter,
            limit=limit,
            correlation_id=_correlation(request),
        )
        await audit.allowed([domain], len(found))
        return CampaignList(
            available=True, items=[campaign_view(s) for s in found], truncated=len(found) >= limit
        )

    @router.post(
        "/domains/{domain}/campaigns",
        response_model=CampaignView,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_campaign(
        request: Request,
        response: Response,
        domain: DomainPath,
        body: CampaignBody,
        scope: ManageScope,
        service: Service,
    ) -> CampaignView:
        stored = await service.create_campaign(
            scope,
            domain,
            CampaignInput(
                campaign_id=body.campaign_id,
                title=body.title,
                attestation_kind=body.attestation_kind,
                first_due_at=body.first_due_at,
                tags=tuple(body.tags),
                cadence_days=body.cadence_days,
                reminder_offsets_days=tuple(body.reminder_offsets_days),
                escalation_days=body.escalation_days,
                valid_for_days=body.valid_for_days,
            ),
            correlation_id=_correlation(request),
        )
        response.headers["ETag"] = stored.etag
        return campaign_view(stored)

    @router.get("/domains/{domain}/campaigns/{campaign_id}", response_model=CampaignView)
    async def get_campaign(
        request: Request,
        response: Response,
        domain: DomainPath,
        campaign_id: CampaignPath,
        audit: CampaignReadAudit,
        service: Service,
    ) -> CampaignView:
        stored = await service.get_campaign(
            audit.scope, domain, campaign_id, correlation_id=_correlation(request)
        )
        await audit.allowed([domain], 1)
        response.headers["ETag"] = stored.etag
        return campaign_view(stored)

    def _move(name: Literal["activate", "close"]) -> None:
        async def move(
            request: Request,
            response: Response,
            domain: DomainPath,
            campaign_id: CampaignPath,
            scope: ManageScope,
            service: Service,
            if_match: IfMatch = None,
        ) -> CampaignView:
            run = service.activate_campaign if name == "activate" else service.close_campaign
            stored = await run(
                scope,
                domain,
                campaign_id,
                if_match=_if_match(if_match),
                correlation_id=_correlation(request),
            )
            response.headers["ETag"] = stored.etag
            return campaign_view(stored)

        move.__name__ = f"{name}_campaign"
        router.add_api_route(
            f"/domains/{{domain}}/campaigns/{{campaign_id}}/{name}",
            move,
            methods=["POST"],
            response_model=CampaignView,
            name=f"{name}_campaign",
        )

    for step in ("activate", "close"):
        _move(step)

    @router.get("/domains/{domain}/campaigns/{campaign_id}/evidence", response_model=EvidenceView)
    async def campaign_evidence(
        request: Request,
        domain: DomainPath,
        campaign_id: CampaignPath,
        audit: EvidenceAudit,
        service: Service,
    ) -> EvidenceView:
        body = await service.evidence(
            audit.scope, domain, campaign_id, correlation_id=_correlation(request)
        )
        await audit.allowed([domain], int(body["total"]))
        return evidence_view(body)

    @router.get("/domains/{domain}/obligations", response_model=ObligationList)
    async def list_obligations(
        request: Request,
        domain: DomainPath,
        audit: ObligationListAudit,
        mine: bool = False,
        campaign_id: Annotated[str | None, Query(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")] = None,
        status_filter: Annotated[StatusQuery, Query(alias="status")] = None,
        after: After = None,
        limit: Limit = 100,
    ) -> ObligationList:
        service = getattr(request.app.state, STATE_ATTRIBUTE, None)
        if not isinstance(service, AttestationService):
            await audit.allowed([domain], 0)
            return ObligationList(
                available=False, unavailable_reason=_off_reason(request), items=[], truncated=False
            )
        found = await service.list_obligations(
            audit.scope,
            domain,
            campaign_id=campaign_id,
            status=status_filter,
            mine=mine,
            limit=limit,
            after_id=after,
            correlation_id=_correlation(request),
        )
        await audit.allowed([domain], len(found))
        return ObligationList(
            available=True,
            items=[_view(audit.scope, s) for s in found],
            truncated=len(found) >= limit,
        )

    @router.get("/domains/{domain}/obligations/{attestation_id}", response_model=ObligationView)
    async def get_obligation(
        request: Request,
        response: Response,
        domain: DomainPath,
        attestation_id: AttestationPath,
        audit: ObligationReadAudit,
        service: Service,
    ) -> ObligationView:
        stored = await service.get_obligation(
            audit.scope, domain, attestation_id, correlation_id=_correlation(request)
        )
        await audit.allowed([domain], 1)
        response.headers["ETag"] = stored.etag
        return _view(audit.scope, stored)

    @router.post(
        "/domains/{domain}/obligations/{attestation_id}/attest", response_model=ObligationView
    )
    async def attest(
        request: Request,
        response: Response,
        domain: DomainPath,
        attestation_id: AttestationPath,
        body: AttestBody,
        scope: AttestScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> ObligationView:
        stored = await service.attest(
            scope,
            domain,
            attestation_id,
            body.statement_code,
            tuple(body.evidence_ids),
            correct=body.correct,
            if_match=_if_match(if_match),
            correlation_id=_correlation(request),
        )
        response.headers["ETag"] = stored.etag
        return _view(scope, stored)

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
