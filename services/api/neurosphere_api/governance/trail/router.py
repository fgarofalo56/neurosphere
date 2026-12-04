"""``GET /api/v1/governance/trail?violation_id=...`` (PRP-109 item 2).

Authorization (clarification 2): ``audit.read`` on the VIOLATION'S domain. The violation is
resolved first, among the domains the caller holds any role in; the permission is then checked on
that violation's own domain, through the usual ``require`` (so a denial is recorded like every
other):

* an id that is not a violation of a domain in the caller's scope (unknown, other customer, other
  cloud, or a domain the caller has no role in) -> 404 ``violation_not_found``;
* a violation of a domain the caller is a member of but holds no ``audit.read`` in -> 403.

The read is audited (``governance.trail_read``, one allowed-read record carrying the domain and a
result count, never the violation's evidence or any content). The assembler reads components the
north-star PRPs already put on ``app.state``; none is added here, and an absent one makes its
steps ``missing`` (see ``assembler.py``).

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Query, Request
from neurosphere_core.audit import AuditRepository
from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.errors import NotFoundError
from neurosphere_core.governance.policy import StoredViolation
from neurosphere_core.hitl import HitlService
from neurosphere_core.notifications.outbox import OutboxStore
from neurosphere_core.scope import IdentityScope

from neurosphere_api.audit.search_store import AuditSearchStore
from neurosphere_api.authz import (
    AuthzState,
    AuthzTarget,
    current_scope,
    get_authz_state,
    require,
)
from neurosphere_api.authz.dependencies import PERMISSION_MARKER
from neurosphere_api.authz.read_audit import ReadAudit
from neurosphere_api.governance.policy.deps import GovernancePolicyPlane, get_plane
from neurosphere_api.governance.trail.assembler import TrailAssembler, TrailSources
from neurosphere_api.governance.trail.models import GovernanceTrail
from neurosphere_api.routers import RouterRegistry

__all__ = ["OPERATION", "PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/governance/trail"
OPERATION: Final = "governance.trail_read"
_UUID: Final = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
_STATE_KEY: Final = "governance_trail_violation"
_MAX_DOMAINS: Final = 100
NOT_FOUND: Final = "violation_not_found"

ViolationQuery = Annotated[str, Query(pattern=_UUID, description="Policy violation id (UUID)")]


def _visible_domains(scope: IdentityScope, now: datetime) -> list[str]:
    """Every domain the caller holds some unexpired role assignment in (sorted, bounded)."""
    domains: set[str] = set()
    for permission in Permission:
        domains |= domains_with_permission(scope, permission, now=now)
    return sorted(domains)[:_MAX_DOMAINS]


async def _load_violation(
    request: Request,
    violation_id: ViolationQuery,
    scope: Annotated[IdentityScope, Depends(current_scope)],
    state: Annotated[AuthzState, Depends(get_authz_state)],
    plane: Annotated[GovernancePolicyPlane, Depends(get_plane)],
) -> StoredViolation:
    """The violation, found only among the caller's domains; stored for the target resolver."""
    now = datetime.fromtimestamp(state.clock(), UTC)
    for domain in _visible_domains(scope, now):
        stored = await plane.violations.get(scope.customer_id, domain, violation_id)
        if stored is None:
            continue
        violation = stored.violation
        if (
            violation.cloud.root == scope.cloud
            and violation.customer_id.root == scope.customer_id
            and violation.domain_id.root == domain
        ):
            setattr(request.state, _STATE_KEY, stored)
            return stored
    raise NotFoundError("no such violation", reason=NOT_FOUND)


def _violation_domain(request: Request, scope: IdentityScope) -> AuthzTarget | None:
    stored = getattr(request.state, _STATE_KEY, None)
    if not isinstance(stored, StoredViolation):
        return None
    return AuthzTarget(domain_id=stored.violation.domain_id.root)


_permitted = require(Permission.AUDIT_READ, _violation_domain)


@dataclass(frozen=True, slots=True)
class TrailAccess:
    """An authorized request: the allowed-read recorder and the violation it was checked on."""

    audit: ReadAudit
    stored: StoredViolation


async def _authorize(
    request: Request,
    loaded: Annotated[StoredViolation, Depends(_load_violation)],
    scope: Annotated[IdentityScope, Depends(current_scope)],
    state: Annotated[AuthzState, Depends(get_authz_state)],
) -> TrailAccess:
    """``audit.read`` on the loaded violation's domain, then the allowed-read recorder.

    Exactly ``audited_read`` (``require`` plus a :class:`ReadAudit` for ``governance.trail_read``),
    written out so the permission check is a step of THIS dependency, after the violation loaded:
    a malformed ``violation_id`` then fails validation (422) and never reaches the check.
    """
    permitted = await _permitted(request, scope, state)
    return TrailAccess(
        audit=ReadAudit(scope=permitted, operation=OPERATION, request=request), stored=loaded
    )


# The route inventory reads the permission off the dependency tree.
setattr(_authorize, PERMISSION_MARKER, Permission.AUDIT_READ)


def _sources(request: Request, scope: IdentityScope) -> TrailSources:
    """The installed components (``None`` for each that is absent or of another type)."""
    state = request.app.state
    audit = getattr(state, "audit_repository", None)
    search = getattr(state, "audit_search_store", None)
    intents = getattr(state, "intent_store", None)
    hitl = getattr(state, "hitl_service", None)
    catalog = getattr(state, "catalog_repository", None)
    notifications = getattr(state, "notifications", None)
    outbox = getattr(notifications, "store", None)
    explorer = getattr(state, "interaction_explorer", None)
    interactions = getattr(explorer, "store", None)
    return TrailSources(
        scope=scope,
        audit=audit if isinstance(audit, AuditRepository) else None,
        search=search if isinstance(search, AuditSearchStore) else None,
        intents=intents if _has(intents, "list") else None,
        hitl=hitl if isinstance(hitl, HitlService) else None,
        outbox=outbox if isinstance(outbox, OutboxStore) else None,
        interactions=interactions if _has(interactions, "get_metadata") else None,
        catalog=catalog if isinstance(catalog, CatalogRepository) else None,
    )


def _has(component: object, method: str) -> bool:
    return component is not None and callable(getattr(component, method, None))


def build_router() -> APIRouter:
    router = APIRouter(tags=["governance-trail"])

    @router.get("", response_model=GovernanceTrail)
    async def read_governance_trail(
        request: Request, access: Annotated[TrailAccess, Depends(_authorize)]
    ) -> GovernanceTrail:
        trail = await TrailAssembler(_sources(request, access.audit.scope)).assemble(access.stored)
        await access.audit.allowed(
            [access.stored.violation.domain_id.root], sum(len(s.audit_ids) for s in trail.steps)
        )
        return trail

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
