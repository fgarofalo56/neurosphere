"""``ScopeGuardedTick``: refuse a connector tick whose domains the worker cannot write (#540).

``gateway_poll``, ``billing_export`` and ``azure_monitor_ai`` post events through the ingest HTTP
API with a producer secret. The projection worker then drops, as out of scope, every event whose
domain is not in the WORKER's own derived scope, so without this check the connector reported
success while nothing appeared. The guard reads the worker's scope (the cached
``ScopeProvider`` the projection role uses; never an event field) before the wrapped tick runs and
raises the same ``worker_domain_access_missing`` failure as ``foundry_discovery``, so
``StatusRecordingTick`` records it. No event is posted when it raises. If the scope cannot be
derived the provider's own error propagates (recorded as ``tick_error``): the guard never invents
a scope and never lets the tick through on a failed lookup.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable

from neurosphere_core.errors import ForbiddenError
from neurosphere_core.sources_status import WORKER_DOMAIN_ACCESS_MISSING

from neurosphere_workers.projections.catalog.scope import ScopeProvider

__all__ = ["ScopeGuardedTick"]


class ScopeGuardedTick:
    """Callable with the shape of a role tick (``async () -> None``)."""

    def __init__(
        self,
        tick: Callable[[], Awaitable[None]],
        scopes: ScopeProvider,
        domains: Iterable[str],
    ) -> None:
        self._tick = tick
        self._scopes = scopes
        self._domains = tuple(domains)

    async def __call__(self) -> None:
        scope = await self._scopes.get()
        if any(domain not in scope.allowed_domains for domain in self._domains):
            raise ForbiddenError(
                "the ingestion worker has no access to the connector domain",
                reason=WORKER_DOMAIN_ACCESS_MISSING,
            )
        await self._tick()
