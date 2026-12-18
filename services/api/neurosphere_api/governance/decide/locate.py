"""Find where an asked-about agent lives, without telling the caller anything (PRP-114 gotcha 2).

The decision route must know the agent's domain and source before it can build the narrow
decision scope, but a producer is not a user and has no derived scope. :class:`CatalogAgentLocator`
does ONE system read: ``CatalogRepository.get_entity`` under a role-less lookup scope covering
the registered domains of the producer's own customer (:func:`~.scope.lookup_scope`), and keeps
only the agent's domain, source and lifecycle (:class:`~.models.AgentFacts`). Nothing read here
is returned to the caller.

Every well-formed agent id costs exactly that one read, whether it is in another cloud or
customer, unknown, or real: the service never short-circuits a foreign id before the lookup, so
the not-permitted answers share one time path (the catalog answers ``None`` for all of them).

Domains come from the domain registry (``admin_config`` kind ``domain``, PRP-44), cached for
:data:`DOMAIN_CACHE_SECONDS` per customer. A customer that registered no domain has no domain to
read: every agent then reads as unknown (runbook: register domains before using decisions).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from typing import Final, Protocol, runtime_checkable

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_core.admin.platform.domains import DOMAIN_KIND
from neurosphere_core.admin.store import MAX_LIST_LIMIT, AdminConfigRepository
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.errors import DependencyTransientError

from neurosphere_api.governance.decide.models import AgentFacts
from neurosphere_api.governance.decide.scope import lookup_scope

__all__ = [
    "CATALOG_UNAVAILABLE",
    "DOMAIN_CACHE_SECONDS",
    "AgentLocator",
    "CatalogAgentLocator",
    "DomainLister",
    "RegisteredDomains",
]

DOMAIN_CACHE_SECONDS: Final = 30.0
CATALOG_UNAVAILABLE: Final = "catalog_unavailable"

_log = logging.getLogger("neurosphere_api.governance.decide")


@runtime_checkable
class AgentLocator(Protocol):
    async def locate(self, cloud: str, customer_id: str, agent_id: str) -> AgentFacts | None:
        """The agent's facts, or ``None`` when it is not in this cloud and customer's catalog.

        Raises ``DependencyTransientError`` when the catalog cannot be read (never ``None``:
        an outage must not read as "unknown agent")."""
        ...


@runtime_checkable
class DomainLister(Protocol):
    async def domains(self, customer_id: str) -> Sequence[str]: ...


class RegisteredDomains:
    """The active registered domains of a customer, cached briefly (see the module docstring)."""

    def __init__(
        self,
        repository: AdminConfigRepository,
        *,
        ttl_seconds: float = DOMAIN_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._repository = repository
        self._ttl = ttl_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, tuple[str, ...]]] = {}

    async def domains(self, customer_id: str) -> Sequence[str]:
        now = self._clock()
        cached = self._cache.get(customer_id)
        if cached is not None and now - cached[0] < self._ttl:
            return cached[1]
        documents = await self._repository.list_by_kind(
            customer_id, DOMAIN_KIND, include_retired=False, limit=MAX_LIST_LIMIT
        )
        ids = tuple(sorted(d.id.root for d in documents if d.status == "active"))
        if len(self._cache) >= 1024:
            self._cache.clear()
        self._cache[customer_id] = (now, ids)
        return ids


class CatalogAgentLocator:
    """:class:`AgentLocator` over the catalog repository and the domain registry."""

    def __init__(self, catalog: CatalogRepository, domains: DomainLister) -> None:
        self._catalog = catalog
        self._domains = domains

    async def locate(self, cloud: str, customer_id: str, agent_id: str) -> AgentFacts | None:
        try:
            domains = await self._domains.domains(customer_id)
        except Exception as exc:
            _log.warning("governance_decide_domains_failed reason=%s", type(exc).__name__)
            raise DependencyTransientError(
                "the catalog cannot be read", reason=CATALOG_UNAVAILABLE
            ) from None
        scope = lookup_scope(cloud, customer_id, domains)
        try:
            entity = await self._catalog.get_entity(scope, agent_id)
        except Exception as exc:
            _log.warning("governance_decide_catalog_failed reason=%s", type(exc).__name__)
            raise DependencyTransientError(
                "the catalog cannot be read", reason=CATALOG_UNAVAILABLE
            ) from None
        if not isinstance(entity, Agent):
            return None
        entity_cloud: object = entity.cloud
        entity_cloud = getattr(entity_cloud, "root", entity_cloud)
        return AgentFacts(
            agent_id=entity.id,
            cloud=str(getattr(entity_cloud, "value", entity_cloud)),
            customer_id=entity.customer_id.root,
            domain_id=entity.domain_id.root,
            source_id=entity.source_id.root,
            lifecycle_status=entity.lifecycle_status.root,
        )
