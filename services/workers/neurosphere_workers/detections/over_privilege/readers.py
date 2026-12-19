"""Worker reader behind the over-privilege rules (PRP-119 item 2).

Walks the catalog from the in-scope workload identities: ``runs_as`` edges in give the subjects,
``entitled_to`` edges out give the entitlements, and observed ``reads``/``writes``/``uses_model``
edges in at the target say whether the subject used it inside the window. Activity evidence is
the subject having aggregate points in the window (``SubjectMetricsReader``); the hour grain is
retained for ``HOUR_RETENTION_DAYS``, so telemetry evidence covers at most that span even when the
window is longer. Everything is read with the worker's derived scope; a hidden (rejected) edge
is neither an entitlement nor use. Output is ids and mode names only.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal

from neurosphere_contracts.catalog.v1.entitled_to import EntitledToRelation
from neurosphere_contracts.catalog.v1.runs_as import RunsAsRelation
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from neurosphere_core.aggregates.models import HOUR_RETENTION_DAYS, AggregateWindow
from neurosphere_core.aggregates.subject import (
    SubjectKind,
    SubjectMetricsReader,
    subject_series_key,
)
from neurosphere_core.catalog import rules
from neurosphere_core.catalog.graph.entitlement_access import identity_state
from neurosphere_core.catalog.graph.latest import present_with_latest
from neurosphere_core.catalog.protocol import (
    CatalogEdge,
    CatalogEntity,
    CatalogRepository,
    EdgeFilter,
    EntityFilter,
    PresentedEdge,
)
from neurosphere_core.detections.over_privilege import (
    EntitlementUse,
    EntitlementUseRead,
    UsageSignal,
)
from neurosphere_core.paging import PageRequest
from neurosphere_core.paging.models import MAX_PAGE_SIZE
from neurosphere_core.scope import IdentityScope

__all__ = ["CatalogEntitlementReader"]

logger = logging.getLogger(__name__)

_SIGNALS: Final[dict[str, tuple[UsageSignal, list[Any]]]] = {
    "grounding_source": ("reads_writes", ["reads", "writes"]),
    "model_deployment": ("uses_model", ["uses_model"]),
}
_MODE: Final = {"reads": "read", "writes": "write", "uses_model": "use"}
_METRIC_KINDS: Final[dict[str, SubjectKind]] = {
    "agent": "agent",
    "agent_version": "agent",
    "tool": "tool",
    "service": "service",
}


def _text(value: Any) -> str | None:
    while hasattr(value, "root"):
        value = value.root
    return None if value is None else str(value)


class CatalogEntitlementReader:
    def __init__(
        self,
        repository: CatalogRepository,
        scope_provider: Callable[[], Awaitable[IdentityScope]],
        domain_ids: Sequence[str],
        *,
        metrics: SubjectMetricsReader | None,
        customer_id: str,
        max_identities: int = 500,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repository
        self._scope_provider = scope_provider
        self._domains = tuple(domain_ids)
        self._metrics = metrics
        self._customer = customer_id
        self._max_identities = max_identities
        self._clock = clock

    async def read(self, window_days: int) -> EntitlementUseRead:
        try:
            return await self._read(window_days)
        except Exception as exc:
            logger.warning(
                "entitlement read failed",
                extra={"event": "worker.over_privilege_unreadable", "error": type(exc).__name__},
            )
            return EntitlementUseRead(status="unreadable", reason="catalog_read_failed")

    async def _read(self, window_days: int) -> EntitlementUseRead:
        scope = await self._scope_provider()
        now = self._clock()
        since = now - timedelta(days=window_days)
        entries: list[EntitlementUse] = []
        truncated = False
        usage_cache: dict[str, dict[str, set[str]] | None] = {}
        activity_cache: dict[str, bool] = {}
        entity_cache: dict[str, CatalogEntity | None] = {}

        async def entity(entity_id: str) -> CatalogEntity | None:
            if entity_id not in entity_cache:
                entity_cache[entity_id] = await self._repo.get_entity(scope, entity_id)
            return entity_cache[entity_id]

        identities, cut = await self._identities(scope)
        truncated = truncated or cut
        for identity in identities:
            subjects, cut = await self._subjects(scope, identity, now, entity)
            truncated = truncated or cut
            if not subjects:
                continue
            entitled, cut = await self._edges(scope, identity.id, "out", ["entitled_to"], now)
            truncated = truncated or cut
            for edge, presented in entitled:
                if not isinstance(edge, EntitledToRelation):
                    continue
                target = await entity(presented.target_id)
                if target is None:
                    continue
                signal = _SIGNALS.get(target.entity_type)
                if signal is not None and target.id not in usage_cache:
                    usage_cache[target.id] = await self._usage(scope, target.id, signal[1], since)
                edge_end = _text(edge.validity.valid_to)
                live = [
                    e for e in edge.entitlements if not _ended(_text(e.valid_to) or edge_end, now)
                ]
                if not live:
                    continue
                top = max(live, key=lambda e: ("read", "write", "admin").index(e.access))
                for runs_edge_id, subject in subjects:
                    actors = {subject.id}
                    agent_id = _text(getattr(subject, "agent_id", None))
                    if agent_id:
                        actors.add(agent_id)
                    used = usage_cache.get(target.id) if signal is not None else None
                    modes = frozenset(m for a in actors for m in (used or {}).get(a, ()))
                    if subject.id not in activity_cache:
                        activity_cache[subject.id] = await self._has_activity(
                            subject, now, min(window_days, HOUR_RETENTION_DAYS)
                        )
                    entries.append(
                        EntitlementUse(
                            subject_id=subject.id,
                            subject_type=subject.entity_type,
                            identity_id=identity.id,
                            identity_collection=identity_state(identity),
                            runs_as_edge_id=runs_edge_id,
                            entitlement_edge_id=presented.edge_id,
                            target_id=target.id,
                            target_type=target.entity_type,
                            access=top.access,
                            usage_signal=signal[0] if signal else None,
                            used_modes=modes,
                            has_activity=activity_cache[subject.id],
                            domain_id=_text(getattr(subject, "domain_id", None)),
                        )
                    )
                    if usage_cache.get(target.id, {}) is None:
                        truncated = True  # the usage read was cut: absence of use is unknown
        return EntitlementUseRead(entries=tuple(entries), truncated=truncated)

    async def _identities(self, scope: IdentityScope) -> tuple[list[WorkloadIdentity], bool]:
        flt = EntityFilter(entity_types=["workload_identity"], domain_ids=list(self._domains))
        found: list[WorkloadIdentity] = []
        cursor: str | None = None
        while True:
            page = await self._repo.list_entities(
                scope, flt, PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor)
            )
            for item in page.items:
                if not isinstance(item, WorkloadIdentity):
                    continue
                if len(found) >= self._max_identities:
                    return found, True
                found.append(item)
            cursor = page.next_cursor
            if cursor is None:
                return found, False

    async def _edges(
        self,
        scope: IdentityScope,
        node_id: str,
        direction: Literal["in", "out"],
        relations: list[Any],
        now: datetime,
    ) -> tuple[list[tuple[CatalogEdge, PresentedEdge]], bool]:
        """One page of presented edges; True when more existed than the page holds."""
        page = await self._repo.list_edges_by_node(
            scope,
            node_id,
            direction,
            EdgeFilter(relation_types=relations),
            PageRequest(page_size=MAX_PAGE_SIZE),
        )
        edges = sorted(page.items, key=lambda e: e.id)
        overrides = await self._repo.list_overrides_for_edges(scope, [e.id for e in edges])
        shown: list[tuple[CatalogEdge, PresentedEdge]] = []
        for edge in edges:
            presented = await present_with_latest(
                self._repo, scope, edge, overrides.get(edge.id, ()), now
            )
            if not presented.hidden:
                shown.append((edge, presented))
        return shown, page.next_cursor is not None

    async def _subjects(
        self,
        scope: IdentityScope,
        identity: WorkloadIdentity,
        now: datetime,
        entity: Callable[[str], Awaitable[CatalogEntity | None]],
    ) -> tuple[list[tuple[str, CatalogEntity]], bool]:
        edges, cut = await self._edges(scope, identity.id, "in", ["runs_as"], now)
        subjects: list[tuple[str, CatalogEntity]] = []
        for edge, presented in edges:
            if not isinstance(edge, RunsAsRelation):
                continue
            subject = await entity(presented.source_id)
            if subject is not None:
                subjects.append((presented.edge_id, subject))
        return subjects, cut

    async def _usage(
        self, scope: IdentityScope, target_id: str, relations: list[Any], since: datetime
    ) -> dict[str, set[str]] | None:
        now = self._clock()
        edges, cut = await self._edges(scope, target_id, "in", relations, now)
        if cut:
            return None
        used: dict[str, set[str]] = {}
        for _edge, presented in edges:
            try:
                seen = rules.parse_timestamp(presented.last_observed.root)
            except ValueError:
                continue
            if seen >= since:
                used.setdefault(presented.source_id, set()).add(_MODE[presented.relation_type])
        return used

    async def _has_activity(self, subject: CatalogEntity, now: datetime, days: int) -> bool:
        kind = _METRIC_KINDS.get(subject.entity_type)
        if kind is None or self._metrics is None:
            return False
        key_id = subject.id
        agent_id = _text(getattr(subject, "agent_id", None))
        if kind == "agent" and agent_id:
            key_id = agent_id
        domain = _text(getattr(subject, "domain_id", None))
        if domain is None:
            return False
        window = AggregateWindow(start=now - timedelta(days=days), end=now)
        try:
            lookup = await self._metrics.latest_subject_points(
                self._customer, domain, kind, [subject_series_key(kind, key_id)], window
            )
        except Exception:
            return False  # unreadable evidence is no evidence
        return any(p.event_count > 0 for p in lookup.points.values())


def _ended(valid_to: str | None, now: datetime) -> bool:
    if not valid_to:
        return False
    try:
        return rules.parse_timestamp(valid_to) <= now
    except ValueError:
        return False
