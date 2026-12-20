"""Incident and alert-rule routes (PRP-132 item 4).

Incidents, mounted at ``/api/v1/incidents``:

| Method | Path                               | Route gate            | Execution check |
|--------|------------------------------------|-----------------------|-----------------|
| GET    | ``""`` (list, filters)             | ``data.read``         | readable only   |
| GET    | ``/{incident_id}``                 | ``data.read``         | incident domain |
| POST   | ``/{incident_id}/acknowledge``     | ``incident.manage``   | incident domain |
| POST   | ``/{incident_id}/assign``          | ``incident.manage``   | incident domain |
| POST   | ``/{incident_id}/comment``         | ``incident.manage``   | incident domain |
| POST   | ``/{incident_id}/resolve``         | ``incident.manage``   | incident domain |
| POST   | ``/{incident_id}/reopen``          | ``incident.manage``   | incident domain |

Alert rules, mounted at ``/api/v1/admin/alert-rules``: ``GET ""``, ``POST ""``,
``GET|PUT /{alert_rule_id}``, ``POST /{alert_rule_id}/disable``; every route needs customer-level
``config.manage`` (the shared deployment-scoped dependency) and the service re-checks it.

The route gate holds the permission in SOME domain; the service then checks the incident's own
domain at execution time. An incident id that is not in one of the caller's readable domains is
404 ``incident_not_found`` with a recorded denial (the same answer for a foreign id and a
missing one). Every change needs ``If-Match`` (missing: 422 ``precondition_required``; stale:
409). Allowed reads append one allowed-read record naming the domains and a count only.

``GET /api/v1/incidents?entity_id=`` is the map's incident view lookup (PRP-77): open
incidents affecting that node, links only.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

import logging
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from neurosphere_core.auth.scope import Permission
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.incidents import StoredIncident
from neurosphere_core.incidents.service import DenialSink, IncidentFilters, IncidentService
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz import DeniedAttempt, require
from neurosphere_api.authz.deployment_scope import require_deployment_admin
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.authz.recorder import SAFE_METHODS
from neurosphere_api.authz.state import AuthzState
from neurosphere_api.incidents.models import (
    AssignBody,
    CommentBody,
    IncidentDetailView,
    IncidentList,
    IncidentView,
    RuleBody,
    RuleCreateBody,
    RuleList,
    RuleView,
    entry_view,
    incident_view,
    rule_view,
)
from neurosphere_api.incidents.plane import OFF_REASON_ATTRIBUTE, STATE_ATTRIBUTE
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "RULES_PREFIX", "build_router", "build_rules_router", "register"]

PREFIX: Final = "/api/v1/incidents"
RULES_PREFIX: Final = "/api/v1/admin/alert-rules"
UNCONFIGURED: Final = "incidents_unconfigured"
_LOG: Final = logging.getLogger("neurosphere_api.incidents")

IncidentPath = Annotated[str, Path(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]
RulePath = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
IfMatch = Annotated[str | None, Header(alias="If-Match", min_length=1, max_length=300)]
StatusQuery = Annotated[
    Literal["open", "acknowledged", "mitigated", "resolved", "closed"] | None, Query()
]
SeverityQuery = Annotated[Literal["low", "medium", "high", "critical"] | None, Query()]
SourceQuery = Annotated[
    Literal["policy_violation", "budget_threshold", "recommendation", "control_failure"] | None,
    Query(),
]
#: A FILTER the server checks against the derived scope (403 outside it), never a scope input.
#: Named ``domain`` because the console client refuses to send ``domain_id`` as a query field.
DomainQuery = Annotated[str | None, Query(alias="domain", min_length=1, max_length=512)]
EntityQuery = Annotated[str | None, Query(min_length=1, max_length=512)]
Limit = Annotated[int, Query(ge=1, le=200)]

ListAudit = Annotated[ReadAudit, Depends(audited_read(Permission.DATA_READ, "incident.list"))]
ReadAuditDep = Annotated[ReadAudit, Depends(audited_read(Permission.DATA_READ, "incident.read"))]
ManageScope = Annotated[IdentityScope, Depends(require(Permission.INCIDENT_MANAGE))]
AdminScope = Annotated[IdentityScope, Depends(require_deployment_admin(Permission.CONFIG_MANAGE))]


def _service(request: Request) -> IncidentService:
    service = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(service, IncidentService):
        raise DependencyTransientError("incidents are not configured", reason=UNCONFIGURED)
    return service


Service = Annotated[IncidentService, Depends(_service)]


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


def _deny(request: Request, scope: IdentityScope) -> DenialSink:
    """The authz denial recorder, bound to this request (no recorder: nothing to record)."""
    state = getattr(request.app.state, "authz", None)
    recorder = state.denial_recorder if isinstance(state, AuthzState) else None

    async def deny(
        permission: str, reason: str, domain_id: str | None, resource_id: str | None
    ) -> None:
        if recorder is None:
            return
        attempt = DeniedAttempt(
            scope=scope,
            permission=permission,
            reason=reason,
            method=request.method,
            path=request.url.path,
            domain_id=domain_id,
            resource_id=resource_id,
            correlation_id=correlation_id_of(request.scope),
        )
        try:
            await recorder.record_denial(attempt)
        except Exception as exc:
            if request.method.upper() not in SAFE_METHODS:
                raise DependencyTransientError(
                    "audit write failed", reason="audit_write_failed"
                ) from exc
            _LOG.warning("denied-attempt audit record failed", extra={"deny_reason": reason})

    return deny


def _etag(response: Response, stored: StoredIncident) -> IncidentView:
    response.headers["ETag"] = stored.etag
    return incident_view(stored)


def build_router() -> APIRouter:
    router = APIRouter(tags=["incidents"])

    @router.get("", response_model=IncidentList)
    async def list_incidents(
        request: Request,
        audit: ListAudit,
        status_filter: Annotated[StatusQuery, Query(alias="status")] = None,
        severity: SeverityQuery = None,
        source: SourceQuery = None,
        domain_id: DomainQuery = None,
        entity_id: EntityQuery = None,
        limit: Limit = 100,
    ) -> IncidentList:
        service = getattr(request.app.state, STATE_ATTRIBUTE, None)
        if not isinstance(service, IncidentService):
            reason = getattr(request.app.state, OFF_REASON_ATTRIBUTE, None)
            await audit.allowed([], 0)
            return IncidentList(
                available=False,
                unavailable_reason=reason or UNCONFIGURED,
                items=[],
                truncated=False,
            )
        found, domains = await service.list_incidents(
            audit.scope,
            IncidentFilters(
                domain_id=domain_id,
                status=status_filter,
                severity=severity,
                source=source,
                entity_id=entity_id,
            ),
            limit=limit,
            deny=_deny(request, audit.scope),
        )
        await audit.allowed(domains, len(found))
        return IncidentList(
            available=True,
            items=[incident_view(s) for s in found],
            truncated=len(found) >= limit,
        )

    @router.get("/{incident_id}", response_model=IncidentDetailView)
    async def get_incident(
        request: Request,
        response: Response,
        incident_id: IncidentPath,
        audit: ReadAuditDep,
        service: Service,
    ) -> IncidentDetailView:
        stored = await service.find(audit.scope, incident_id, deny=_deny(request, audit.scope))
        timeline = await service.timeline(stored)
        await audit.allowed([stored.incident.domain_id.root], 1)
        view = _etag(response, stored)
        return IncidentDetailView(**view.model_dump(), timeline=[entry_view(e) for e in timeline])

    def _move_route(move: Literal["acknowledge", "resolve", "reopen"]) -> None:
        async def change_status(
            request: Request,
            response: Response,
            incident_id: IncidentPath,
            scope: ManageScope,
            service: Service,
            if_match: IfMatch = None,
        ) -> IncidentView:
            stored = await service.move(
                scope,
                incident_id,
                move,
                if_match=if_match,
                correlation_id=_correlation(request),
                deny=_deny(request, scope),
            )
            return _etag(response, stored)

        change_status.__name__ = f"{move}_incident"
        router.add_api_route(
            f"/{{incident_id}}/{move}",
            change_status,
            methods=["POST"],
            response_model=IncidentView,
            name=f"{move}_incident",
        )

    for move in ("acknowledge", "resolve", "reopen"):
        _move_route(move)

    @router.post("/{incident_id}/assign", response_model=IncidentView)
    async def assign_incident(
        request: Request,
        response: Response,
        incident_id: IncidentPath,
        body: AssignBody,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> IncidentView:
        stored = await service.assign(
            scope,
            incident_id,
            body.owner_id,
            if_match=if_match,
            correlation_id=_correlation(request),
            deny=_deny(request, scope),
        )
        return _etag(response, stored)

    @router.post("/{incident_id}/comment", response_model=IncidentView)
    async def comment_incident(
        request: Request,
        response: Response,
        incident_id: IncidentPath,
        body: CommentBody,
        scope: ManageScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> IncidentView:
        stored = await service.comment(
            scope,
            incident_id,
            body.text,
            if_match=if_match,
            correlation_id=_correlation(request),
            deny=_deny(request, scope),
        )
        return _etag(response, stored)

    return router


def build_rules_router() -> APIRouter:
    router = APIRouter(tags=["alert-rules"])

    @router.get("", response_model=RuleList)
    async def list_rules(request: Request, scope: AdminScope) -> RuleList:
        service = getattr(request.app.state, STATE_ATTRIBUTE, None)
        if not isinstance(service, IncidentService):
            reason = getattr(request.app.state, OFF_REASON_ATTRIBUTE, None)
            return RuleList(available=False, unavailable_reason=reason or UNCONFIGURED, items=[])
        found = await service.list_rules(scope, deny=_deny(request, scope))
        return RuleList(available=True, items=[rule_view(r) for r in found])

    @router.post("", response_model=RuleView, status_code=status.HTTP_201_CREATED)
    async def create_rule(
        request: Request,
        response: Response,
        body: RuleCreateBody,
        scope: AdminScope,
        service: Service,
    ) -> RuleView:
        fields = body.model_dump(exclude={"alert_rule_id"})
        stored = await service.create_rule(
            scope,
            body.alert_rule_id,
            fields,
            correlation_id=_correlation(request),
            deny=_deny(request, scope),
        )
        response.headers["ETag"] = stored.etag
        return rule_view(stored)

    @router.get("/{alert_rule_id}", response_model=RuleView)
    async def get_rule(
        request: Request,
        response: Response,
        alert_rule_id: RulePath,
        scope: AdminScope,
        service: Service,
    ) -> RuleView:
        stored = await service.get_rule(scope, alert_rule_id, deny=_deny(request, scope))
        response.headers["ETag"] = stored.etag
        return rule_view(stored)

    @router.put("/{alert_rule_id}", response_model=RuleView)
    async def update_rule(
        request: Request,
        response: Response,
        alert_rule_id: RulePath,
        body: RuleBody,
        scope: AdminScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> RuleView:
        stored = await service.update_rule(
            scope,
            alert_rule_id,
            body.model_dump(),
            if_match=if_match,
            correlation_id=_correlation(request),
            deny=_deny(request, scope),
        )
        response.headers["ETag"] = stored.etag
        return rule_view(stored)

    @router.post("/{alert_rule_id}/disable", response_model=RuleView)
    async def disable_rule(
        request: Request,
        response: Response,
        alert_rule_id: RulePath,
        scope: AdminScope,
        service: Service,
        if_match: IfMatch = None,
    ) -> RuleView:
        stored = await service.disable_rule(
            scope,
            alert_rule_id,
            if_match=if_match,
            correlation_id=_correlation(request),
            deny=_deny(request, scope),
        )
        response.headers["ETag"] = stored.etag
        return rule_view(stored)

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
    registry.register(RULES_PREFIX, build_rules_router())
