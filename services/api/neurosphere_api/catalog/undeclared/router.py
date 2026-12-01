"""Undeclared-agent and completeness routes (PRP-76 item 4), mounted at their own prefixes
under ``/api/v1/catalog`` (deprecated aliases ``/catalog/undeclared-agents`` and
``/catalog/completeness``).

| Method | Path                   | Permission    | Audit operation       |
|--------|------------------------|---------------|-----------------------|
| GET    | ``/undeclared-agents`` | ``data.read`` | ``catalog.undeclared``  |
| GET    | ``/completeness``      | ``data.read`` | ``catalog.completeness`` |

Scope comes only from the server identity; the optional ``domain_id`` can only narrow it. Reads
are limited to the domains where the caller holds ``data.read``. The allowed-read audit record
holds the domains read and the row count, never an entity id.
"""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Query
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog import CatalogRepository

from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.catalog.curation.dependencies import get_clock, get_repository
from neurosphere_api.catalog.curation.service import Clock
from neurosphere_api.catalog.undeclared.models import (
    CompletenessResponse,
    UndeclaredAgentsResponse,
)
from neurosphere_api.catalog.undeclared.service import UndeclaredService
from neurosphere_api.deprecation import register_with_alias
from neurosphere_api.routers import RouterRegistry

__all__ = [
    "COMPLETENESS_ALIAS_PREFIX",
    "COMPLETENESS_PREFIX",
    "UNDECLARED_ALIAS_PREFIX",
    "UNDECLARED_PREFIX",
    "build_completeness_router",
    "build_undeclared_router",
    "register",
]

#: Two prefixes, because a registry prefix holds one router and ``/api/v1/catalog`` is taken.
UNDECLARED_PREFIX = "/api/v1/catalog/undeclared-agents"
COMPLETENESS_PREFIX = "/api/v1/catalog/completeness"
#: Deprecated aliases for one release, like every catalog route.
UNDECLARED_ALIAS_PREFIX = "/catalog/undeclared-agents"
COMPLETENESS_ALIAS_PREFIX = "/catalog/completeness"

UndeclaredAudit = Annotated[
    ReadAudit, Depends(audited_read(Permission.DATA_READ, "catalog.undeclared"))
]
CompletenessAudit = Annotated[
    ReadAudit, Depends(audited_read(Permission.DATA_READ, "catalog.completeness"))
]
Repository = Annotated[CatalogRepository, Depends(get_repository)]
ClockDep = Annotated[Clock, Depends(get_clock)]
DomainParam = Annotated[str | None, Query(max_length=512)]

_UNDECLARED_DESCRIPTION: Final = (
    "Draft agents the telemetry projection created that no steward has registered, with first "
    "and last seen taken from their edges. Registered (active), deprecated and non-telemetry "
    "drafts are absent. Candidates still in quarantine are not listed. Reads are bounded: "
    "`truncated` is true when the entity scan, the row cap or any edge scan hit its bound, so "
    "the list is partial. Scope comes only from the caller's identity; domain_id narrows within "
    "it."
)
_COMPLETENESS_DESCRIPTION: Final = (
    "Counts and ratios of registered (active) agents in the caller's readable domains that carry "
    "an owner, a version label and capability tags. A ratio is null when there are no agents. "
    "Each metric states its basis; a metric whose field the contract lacks is `unavailable` with "
    "a reason code. The numbers describe metadata presence inside a bounded scan and say "
    "nothing about quality or compliance; `truncated` marks a partial result."
)


def build_undeclared_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.get(
        "",
        response_model=UndeclaredAgentsResponse,
        summary="Telemetry-discovered agents awaiting registration",
        description=_UNDECLARED_DESCRIPTION,
    )
    async def undeclared_agents(
        audit: UndeclaredAudit,
        repository: Repository,
        clock: ClockDep,
        domain_id: DomainParam = None,
    ) -> UndeclaredAgentsResponse:
        service = UndeclaredService(repository, clock)
        response = await service.undeclared(audit.scope, domain_id)
        await audit.allowed({row.domain_id for row in response.items}, response.total)
        return response

    return router


def build_completeness_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.get(
        "",
        response_model=CompletenessResponse,
        summary="Registration metadata completeness of active agents",
        description=_COMPLETENESS_DESCRIPTION,
    )
    async def completeness(
        audit: CompletenessAudit, repository: Repository, clock: ClockDep
    ) -> CompletenessResponse:
        service = UndeclaredService(repository, clock)
        response = await service.completeness(audit.scope)
        await audit.allowed(service.readable_domains(audit.scope), response.total)
        return response

    return router


def register(registry: RouterRegistry) -> None:
    register_with_alias(
        registry,
        build_undeclared_router(),
        prefix=UNDECLARED_PREFIX,
        alias_prefix=UNDECLARED_ALIAS_PREFIX,
    )
    register_with_alias(
        registry,
        build_completeness_router(),
        prefix=COMPLETENESS_PREFIX,
        alias_prefix=COMPLETENESS_ALIAS_PREFIX,
    )
