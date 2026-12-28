"""``GET /api/v1/admin/identity/claim-mapped-principals``: who got a mapped role lately (#333).

A person whose roles come from the Entra role mapping, or from its ``owners`` list, has no policy
document, so the principals list does not show them. This read view fills the gap from what the API
already records: one ``identity.claim_role_applied`` record per token, on the customer control
domain's chain.

Per person: the pseudonymous principal id, when a mapped role was last applied, and the roles, claim
kinds and number of domains of that record. Nothing else of the audit trail is returned, and nothing
in it names a person, a group or a claim value. The window is :data:`WINDOW` and at most
:data:`MAX_RECORDS` records are read; ``truncated`` says that older ones were left out.

The route needs ``policy.manage`` on the customer control domain, like the role mapping view: an
administrator does not hold ``audit.read``, and this is the identity part of those records only.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request
from neurosphere_contracts.audit.v1.audit_record import AuditRecord
from neurosphere_core.audit import domain_audit_chain_id
from neurosphere_core.auth.scope import Permission, customer_control_domain_id
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.scope import IdentityScope
from pydantic import BaseModel, ConfigDict

from neurosphere_api.audit.search_store import AuditSearchFilter, AuditSearchStore
from neurosphere_api.authz import AuthzState, get_authz_state, require_deployment_admin
from neurosphere_api.authz.claim_audit import CLAIM_ROLE_APPLIED_OPERATION

__all__ = [
    "CLAIM_PRINCIPALS_PATH",
    "ClaimMappedPrincipal",
    "ClaimMappedPrincipals",
    "build_claim_principals_router",
    "claim_mapped_principals",
]

CLAIM_PRINCIPALS_PATH: Final = "/claim-mapped-principals"
WINDOW: Final = timedelta(days=30)
MAX_RECORDS: Final = 500

_PolicyAdmin = Annotated[IdentityScope, Depends(require_deployment_admin(Permission.POLICY_MANAGE))]
_DESCRIPTION: Final = (
    "People who got a role from the Entra role mapping in the last 30 days, newest first. "
    "They have no stored policy document unless an administrator gave them one."
)


class ClaimMappedPrincipal(BaseModel):
    """One person, as of the last token a mapped role was applied to."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_id: str
    last_seen_at: str
    roles: list[str]
    #: ``roles`` (app role), ``groups`` or ``owner``.
    claims: list[str]
    domain_count: int


class ClaimMappedPrincipals(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    window_days: int
    #: True when more records exist in the window than were read: someone may be missing.
    truncated: bool
    items: list[ClaimMappedPrincipal]


def _fields(record: AuditRecord) -> dict[str, str]:
    """``key=value`` members of the record's detail code (``claim_role_applied_detail``)."""
    detail = record.outcome.detail if record.outcome is not None else None
    pairs = (part.partition("=") for part in (detail or "").split(":"))
    return {name: value for name, separator, value in pairs if separator}


def _principal(record: AuditRecord, prefix: str) -> ClaimMappedPrincipal:
    fields = _fields(record)
    domains = fields.get("domains", "")
    return ClaimMappedPrincipal(
        principal_id=f"{prefix}{record.actor.principal_pseudonym}",
        last_seen_at=record.recorded_at.root,
        roles=[role for role in fields.get("roles", "").split(".") if role],
        claims=[claim for claim in fields.get("claims", "").split(".") if claim],
        domain_count=int(domains) if domains.isdecimal() else 0,
    )


async def claim_mapped_principals(
    store: AuditSearchStore, scope: IdentityScope, now: datetime
) -> ClaimMappedPrincipals:
    """The view for the customer of ``scope``. The chain comes from the scope, never from input."""
    cloud, customer = str(scope.cloud), scope.customer_id
    chain = domain_audit_chain_id(customer, customer_control_domain_id(cloud, customer))
    window = AuditSearchFilter(
        since=now - WINDOW,
        until=now + timedelta(minutes=1),  # records of this very moment, other replicas' included
        operation=CLAIM_ROLE_APPLIED_OPERATION,
        outcome="succeeded",
    )
    records = await store.search(chain, window, before=None, limit=MAX_RECORDS)
    newest: dict[str, ClaimMappedPrincipal] = {}
    for record in records:  # newest first; mapped roles go to people only, never to an app
        found = _principal(record, f"{cloud}:{customer}:entra:person:")
        newest.setdefault(found.principal_id, found)
    return ClaimMappedPrincipals(
        window_days=WINDOW.days,
        truncated=len(records) >= MAX_RECORDS,
        items=list(newest.values()),
    )


def build_claim_principals_router() -> APIRouter:
    router = APIRouter(tags=["admin-identity"])

    @router.get(
        CLAIM_PRINCIPALS_PATH, response_model=ClaimMappedPrincipals, description=_DESCRIPTION
    )
    async def list_claim_mapped_principals(
        request: Request,
        scope: _PolicyAdmin,
        state: Annotated[AuthzState, Depends(get_authz_state)],
    ) -> ClaimMappedPrincipals:
        store = getattr(request.app.state, "audit_search_store", None)
        if not isinstance(store, AuditSearchStore):
            raise DependencyTransientError(
                "audit search is not configured", reason="audit_search_unconfigured"
            )
        return await claim_mapped_principals(
            store, scope, datetime.fromtimestamp(state.clock(), UTC)
        )

    return router
