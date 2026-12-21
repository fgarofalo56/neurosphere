"""Incident ticket routes (PRP-133 item 4), mounted at ``/api/v1/incidents/{incident_id}/tickets``.

Every route is gated on ``incident.manage``; the execution checks run on the incident's own
domain: ``GET ""`` needs ``incident.manage``; ``POST /draft`` needs ``incident.manage`` and
``action.propose``; ``POST /link`` needs ``incident.manage`` and ``If-Match``.

* ``GET`` returns the ticket systems (GitHub Issues available or not with a reason code;
  ServiceNow and Jira ``not_built`` with their verification reason), the exact ticket a draft
  would create now, the incident's ticket references and its ``ticket_create`` intents.
* ``POST /draft`` renders the ticket SERVER-SIDE from the stored incident (fixed template, scope
  filtered entities, PRP-101 guard) and drafts a ``ticket_create`` intent through
  ``ActionApi.draft(..., governed_route=True)``. ``ticket_create`` is a governed-route kind: the
  generic, chat and MCP draft paths are refused (``governed_route_required``), so no caller can
  hand-build a ticket. The repository and host are the CONFIGURED ones (read from the registered
  connector), never the request. The intent then follows the one executor path: validate (the
  connector re-checks the diff), confirm (the hash binds the exact title and body), approval by
  someone other than the requester (pinned), the executor's recheck, apply, verify, rollback.
* ``POST /link`` records the verified ticket of a succeeded intent on the incident
  (``TicketLinker``): ``TicketRef`` plus a ``ticket_created`` timeline entry, audited.

A foreign or missing incident id is the same 404 ``incident_not_found`` with a recorded denial.
A second ticket for the same system needs ``allow_additional`` (409 ``ticket_exists``). Audit
details are ids and reason codes only; the ticket body never reaches an audit record or a log.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.actions import StoredIntent
from neurosphere_core.actions.state_machine import TERMINAL_STATES
from neurosphere_core.auth.scope import Permission
from neurosphere_core.auth.scope.permissions import permits
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    ForbiddenError,
)
from neurosphere_core.incidents import StoredIncident
from neurosphere_core.incidents.models import incident_canonical_id
from neurosphere_core.incidents.service import DenialSink, IncidentService
from neurosphere_core.incidents.ticketing import (
    GITHUB_ISSUES,
    TICKET_CREATE_KIND,
    TICKET_ENTITY_TYPE,
    UNDO_STATEMENT,
    TicketPlan,
    TicketSystemRegistry,
    build_ticket_plan,
    ticket_diff,
    ticket_target_version,
)
from neurosphere_core.incidents.ticketing.linker import TicketLinker
from neurosphere_core.scope import IdentityScope
from pydantic import BaseModel, ConfigDict, Field

from neurosphere_api.actions.dependencies import ActionPlane, get_action_plane
from neurosphere_api.actions.models import ActionView, DraftIntentBody
from neurosphere_api.actions.service import ActionApi
from neurosphere_api.authz import DeniedAttempt, require
from neurosphere_api.authz.recorder import SAFE_METHODS
from neurosphere_api.authz.state import AuthzState
from neurosphere_api.incidents.models import IncidentView, incident_view
from neurosphere_api.incidents.plane import STATE_ATTRIBUTE
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = [
    "PREFIX",
    "TICKETS_UNAVAILABLE",
    "TICKET_EXISTS",
    "TicketDraftBody",
    "TicketDraftView",
    "TicketLinkBody",
    "TicketPanelView",
    "build_router",
    "register",
]

PREFIX: Final = "/api/v1/incidents/{incident_id}/tickets"
TICKET_EXISTS: Final = "ticket_exists"
TICKETS_UNAVAILABLE: Final = "tickets_github_unavailable"
ACTION_PROPOSE_MISSING: Final = "action_propose_missing"
_UNCONFIGURED: Final = "incidents_unconfigured"
_WRITE_TARGETS: Final = "write_targets"
_CATALOG: Final = "catalog_repository"
#: Preview without a key: only the marker line then differs from the drafted ticket's.
_PREVIEW_KEY: Final = "preview-key-unbound"
_LOG: Final = logging.getLogger("neurosphere_api.incidents.tickets")

IncidentPath = Annotated[str, Path(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]
IfMatch = Annotated[str | None, Header(alias="If-Match", min_length=1, max_length=300)]
ManageScope = Annotated[IdentityScope, Depends(require(Permission.INCIDENT_MANAGE))]
Actions = Annotated[ActionPlane, Depends(get_action_plane)]


# -- wire models ---------------------------------------------------------------------------------


class TicketSystemView(BaseModel):
    system: Literal["github_issues", "servicenow", "jira"]
    display_name: str
    status: Literal["built", "not_built"]
    available: bool
    reason: str | None
    verification_file: str


class TicketPreview(BaseModel):
    """The exact ticket a draft would create now (what the approver will see)."""

    system: Literal["github_issues"]
    host: str
    repository: str
    title: str
    body: str
    labels: list[str]
    undo: str
    entities_hidden: int


class TicketIntentView(BaseModel):
    intent_id: str
    state: str
    created_at: str
    linked: bool


class TicketPanelView(BaseModel):
    incident_id: str
    etag: str
    systems: list[TicketSystemView]
    preview: TicketPreview | None
    preview_reason: str | None
    intents: list[TicketIntentView]
    ticket_count: int


class TicketDraftBody(BaseModel):
    """``POST .../draft``. Repository, host, title and body are never taken from here."""

    model_config = ConfigDict(extra="ignore")

    system: Literal["github_issues", "servicenow", "jira"] = "github_issues"
    allow_additional: bool = False
    idempotency_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{16,128}$")]
    # Chat and MCP never draft through this route (#654), so a REST caller cannot claim them.
    channel: Literal["button", "rest"] = "button"


class TicketDraftView(BaseModel):
    intent: ActionView
    ticket: TicketPreview


class TicketLinkBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    intent_id: Annotated[
        str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    ]


# -- helpers -------------------------------------------------------------------------------------


def _service(request: Request) -> IncidentService:
    service = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(service, IncidentService):
        raise DependencyTransientError("incidents are not configured", reason=_UNCONFIGURED)
    return service


Service = Annotated[IncidentService, Depends(_service)]


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


def _deny(request: Request, scope: IdentityScope) -> DenialSink:
    """The authz denial recorder bound to this request (same as the incident routes)."""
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


def _connector(request: Request, domain: str) -> Any | None:
    """The registered GitHub Issues connector for the incident's domain, or ``None``."""
    from neurosphere_core.actions.targets import resolve_write_target

    targets = getattr(request.app.state, _WRITE_TARGETS, None)
    if targets is None:
        return None
    try:
        found = resolve_write_target(targets, TICKET_CREATE_KIND, target_key=domain)
    except Exception:
        return None
    return found if getattr(found, "target", None) is not None else None


def _unavailable_reason(cloud: str) -> str:
    """Why GitHub Issues is not registered here (a reason code, never a setting value)."""
    from neurosphere_core.incidents.ticketing.settings import (
        TICKETS_SETTINGS_INVALID,
        load_tickets_settings,
        resolve_target,
    )

    try:
        settings = load_tickets_settings()
    except ValueError:
        return TICKETS_SETTINGS_INVALID
    found = resolve_target(settings, cloud=cloud)
    return found if isinstance(found, str) else TICKETS_UNAVAILABLE


def _systems(available: bool, reason: str | None) -> list[TicketSystemView]:
    rows = []
    for row in TicketSystemRegistry().rows():
        is_github = row.system == GITHUB_ISSUES
        rows.append(
            TicketSystemView(
                system=row.system,
                display_name=row.display_name,
                status=row.status,
                available=is_github and available,
                reason=(reason if is_github and not available else None)
                if is_github
                else row.reason,
                verification_file=row.verification_file,
            )
        )
    return rows


def _deep_link(incident_id: str, domain: str) -> str:
    from urllib.parse import urlencode

    from neurosphere_core.incidents.ticketing.settings import console_base

    try:
        origin = console_base()
    except ValueError:
        origin = ""
    query = urlencode({"domain_id": domain, "incident_id": incident_id})
    return f"{origin}/incidents/detail?{query}"


def _visibility(request: Request, scope: IdentityScope) -> Callable[[str], Awaitable[bool]]:
    repository = getattr(request.app.state, _CATALOG, None)

    async def visible(entity_id: str) -> bool:
        if not isinstance(repository, CatalogRepository):
            return False  # fail closed: without the catalog nothing is listed, all are counted
        return await repository.get_entity(scope, entity_id) is not None

    return visible


async def _rule_name(service: IncidentService, stored: StoredIncident) -> str | None:
    incident = stored.incident
    if incident.alert_rule_id is None:
        return None
    rule = await service.stores.rules.get(
        incident.customer_id.root, incident.domain_id.root, incident.alert_rule_id.root
    )
    if rule is None:
        return None
    name = rule.rule.display_name
    return str(getattr(name, "root", name))


async def _plan(
    request: Request,
    scope: IdentityScope,
    service: IncidentService,
    stored: StoredIncident,
    connector: Any,
    idempotency_key: str,
) -> TicketPlan:
    target = connector.target
    principal = scope.to_contract().principal.principal_id
    return await build_ticket_plan(
        stored,
        rule_name=await _rule_name(service, stored),
        visible=_visibility(request, scope),
        deep_link=_deep_link(stored.incident.incident_id.root, stored.incident.domain_id.root),
        requester_id=str(getattr(principal, "root", principal)),
        idempotency_key=idempotency_key,
        host=target.host,
        repository=target.repository,
    )


def _preview(plan: TicketPlan) -> TicketPreview:
    return TicketPreview(
        system="github_issues",
        host=plan.host,
        repository=plan.repository,
        title=plan.draft.title,
        body=plan.draft.body,
        labels=list(plan.draft.labels),
        undo=UNDO_STATEMENT,
        entities_hidden=plan.facts.entities_hidden,
    )


async def _ticket_intents(plane: ActionPlane, stored: StoredIncident) -> list[StoredIntent]:
    incident = stored.incident
    canonical = incident_canonical_id(
        incident.cloud.root, incident.customer_id.root, incident.incident_id.root
    )
    page = await plane.intents.list(incident.customer_id.root, incident.domain_id.root, limit=200)
    return [
        s
        for s in page.items
        if s.intent.action_kind == TICKET_CREATE_KIND and s.intent.target.canonical_id == canonical
    ]


async def _require_propose(
    scope: IdentityScope, domain: str, plane: ActionPlane, deny: DenialSink
) -> None:
    if not permits(scope, Permission.ACTION_PROPOSE, now=plane.now(), domain_id=domain):
        await deny(Permission.ACTION_PROPOSE.value, ACTION_PROPOSE_MISSING, domain, None)
        raise ForbiddenError("this operation needs `action.propose`", reason=ACTION_PROPOSE_MISSING)


# -- routes --------------------------------------------------------------------------------------


def build_router() -> APIRouter:
    router = APIRouter(tags=["incidents"])

    @router.get(
        "",
        response_model=TicketPanelView,
        summary="Ticket systems, the exact ticket a draft would create, and ticket intents",
    )
    async def get_incident_tickets(
        request: Request,
        incident_id: IncidentPath,
        scope: ManageScope,
        service: Service,
        plane: Actions,
        idempotency_key: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9._:-]{16,128}$")] = None,
    ) -> TicketPanelView:
        deny = _deny(request, scope)
        linker = TicketLinker(service, plane.audit, clock=plane.now)
        stored = await linker.manageable(scope, incident_id, deny)
        domain = stored.incident.domain_id.root
        connector = _connector(request, domain)
        reason = None if connector is not None else _unavailable_reason(scope.cloud)
        preview: TicketPreview | None = None
        preview_reason = reason
        if connector is not None:
            try:
                key = idempotency_key or _PREVIEW_KEY
                plan = await _plan(request, scope, service, stored, connector, key)
                preview = _preview(plan)
            except Exception as exc:
                preview_reason = getattr(exc, "reason", None) or "ticket_preview_failed"
        linked = {ref.intent_id.root for ref in stored.incident.ticket_refs}
        intents = [
            TicketIntentView(
                intent_id=s.intent_id,
                state=s.state,
                created_at=s.intent.created_at.root,
                linked=s.intent_id in linked,
            )
            for s in await _ticket_intents(plane, stored)
        ]
        return TicketPanelView(
            incident_id=incident_id,
            etag=stored.etag,
            systems=_systems(connector is not None, reason),
            preview=preview,
            preview_reason=preview_reason,
            intents=intents,
            ticket_count=len(stored.incident.ticket_refs),
        )

    @router.post(
        "/draft",
        response_model=TicketDraftView,
        summary="Draft a ticket_create intent for an incident",
        description=(
            "Renders the ticket from the stored incident (ids and links only) and drafts a "
            "`ticket_create` intent whose diff is that exact ticket. Needs `incident.manage` and "
            "`action.propose` on the incident's domain. The intent needs approval by someone "
            "other than the requester; undo closes the issue, it never deletes it."
        ),
    )
    async def draft_incident_ticket(
        request: Request,
        response: Response,
        incident_id: IncidentPath,
        body: TicketDraftBody,
        scope: ManageScope,
        service: Service,
        plane: Actions,
    ) -> TicketDraftView:
        deny = _deny(request, scope)
        linker = TicketLinker(service, plane.audit, clock=plane.now)
        stored = await linker.manageable(scope, incident_id, deny)
        incident = stored.incident
        domain = incident.domain_id.root
        await _require_propose(scope, domain, plane, deny)
        TicketSystemRegistry().require_built(body.system)
        connector = _connector(request, domain)
        if connector is None:
            raise CapabilityUnavailableError(
                _unavailable_reason(scope.cloud),
                "GitHub Issues is not available in this deployment",
            )
        if not body.allow_additional:
            principal = scope.to_contract().principal.principal_id
            me = str(getattr(principal, "root", principal))
            existing = any(r.system == GITHUB_ISSUES for r in incident.ticket_refs) or any(
                (s.state not in TERMINAL_STATES or s.state == "succeeded")
                # A replay of this caller's own request is answered by the action service.
                and not (s.principal_id == me and s.intent.idempotency_key == body.idempotency_key)
                for s in await _ticket_intents(plane, stored)
            )
            if existing:
                raise CapabilityUnavailableError(
                    TICKET_EXISTS,
                    "this incident already has a ticket or a ticket request; "
                    "set allow_additional to request another",
                )
        plan = await _plan(request, scope, service, stored, connector, body.idempotency_key)
        draft = DraftIntentBody(
            action_kind=TICKET_CREATE_KIND,
            target=TargetRef(
                canonical_id=plan.facts.incident_canonical_id, entity_type=TICKET_ENTITY_TYPE
            ),
            target_version=ticket_target_version(plan),
            proposed_diff=ticket_diff(plan),
            idempotency_key=body.idempotency_key,
            channel=body.channel,
        )
        view, created = await ActionApi(plane).draft(
            scope, domain, draft, _correlation(request), governed_route=True
        )
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return TicketDraftView(intent=view, ticket=_preview(plan))

    @router.post(
        "/link",
        response_model=IncidentView,
        summary="Record a verified ticket on the incident",
    )
    async def link_incident_ticket(
        request: Request,
        response: Response,
        incident_id: IncidentPath,
        body: TicketLinkBody,
        scope: ManageScope,
        service: Service,
        plane: Actions,
        if_match: IfMatch = None,
    ) -> IncidentView:
        linker = TicketLinker(service, plane.audit, clock=plane.now)

        async def load(domain: str, intent_id: str) -> StoredIntent | None:
            return await plane.intents.get(scope.customer_id, domain, intent_id)

        stored = await linker.link(
            scope,
            incident_id,
            load,
            body.intent_id,
            if_match=if_match,
            correlation_id=_correlation(request),
            deny=_deny(request, scope),
        )
        response.headers["ETag"] = stored.etag
        return incident_view(stored)

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
