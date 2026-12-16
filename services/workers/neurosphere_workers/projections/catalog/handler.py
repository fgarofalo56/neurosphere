"""Catalog sink handler for ``OutboxReader.drain(SINK_CATALOG, ...)`` (PRP-10 item 3).

Per ``event`` outbox entry: load the trace event, map its span to inferred edges, then for each
edge ``rules.merge_observation`` -> ``put_edge`` (ETag) -> ``record_observation``, and enqueue a
``ReviewItem`` when re-inference conflicts with a lock or a curated reject.

Delivery is at-least-once, so everything is idempotent: edge IDs and observation IDs are
deterministic, an unchanged edge is not rewritten, and review items are idempotent by ID.
The handler RAISES on any failure (transient repo error, missing event, stale version past the
retry bound), so ``OutboxReader`` never advances the checkpoint past an entry that is not durable.
The durable write order (edge, then observation, then review item) converges on replay after a
crash between any two of them.

The worker writes only inside its derived ``IdentityScope``: an event whose cloud, customer or
domain the scope does not cover is skipped and counted, never written and never an exception that
would wedge the checkpoint. Such a candidate is written to a ``CandidateQuarantine`` record
before the entry is acknowledged, then counted in ``skipped_out_of_scope``.

Entity discovery: before an edge is written, the entities it references (Agent, ModelDeployment,
Tool) are created if absent, as ``draft`` entities marked ``attributes.discovered_from =
"telemetry"``. Create-if-absent only: an existing declared or curated entity is never read back
into an update, and a create conflict is success, so replays are idempotent. The telemetry event
carries no agent version, so no AgentVersion entity is discovered.

Outbox scope: the outbox is per customer and the worker scope is for exactly one customer. An
entry for a foreign customer raises ``ForbiddenError`` and wedges this sink's checkpoint BY
DESIGN: a mis-routed entry is a configuration fault to surface, never to skip silently.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Protocol, runtime_checkable

from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from neurosphere_core.catalog.protocol import AliasKey, CatalogRepository
from neurosphere_core.catalog.repo.engine import ENTITY_ID_TAKEN_REASON
from neurosphere_core.catalog.review_queue import ReviewQueue
from neurosphere_core.catalog.rules import MergeOutcome, format_timestamp, merge_observation
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    StaleVersionError,
)
from neurosphere_core.scope import IdentityScope

from neurosphere_workers.projections.catalog.discovery import (
    agent_discovery_entity,
    build_entity,
    referenced_entity_ids,
)
from neurosphere_workers.projections.catalog.mapping import (
    EdgeCandidate,
    build_edge,
    data_access_candidates,
    delegation_candidate,
    deterministic_model_id,
    model_alias_value,
    model_call_candidate,
    slug,
    tool_call_candidates,
)
from neurosphere_workers.projections.catalog.quarantine import (
    REASON_ENTITY_COLLISION,
    REASON_OUT_OF_SCOPE,
    CandidateQuarantine,
    CandidateQuarantineRecord,
    InMemoryCandidateQuarantine,
)
from neurosphere_workers.projections.catalog.scope import ScopeProvider
from neurosphere_workers.projections.catalog.source import LoadedEvent, TraceEventSource
from neurosphere_workers.projections.outbox import OutboxEntry
from neurosphere_workers.runtime.settings import CatalogProjectionSettings

_LOG = logging.getLogger(__name__)
DEFAULT_QUARANTINE_WARN: Final = 100
"""Skipped candidates per process lifetime before one WARNING (counts only, never ids)."""

REASON_ASSET_UNRESOLVED: Final = "asset_unresolved"
"""Quarantine reason for a reads/writes candidate whose asset is not in the catalog.

Assets are never created from telemetry (PRP-73): the candidate is parked instead.
"""

MAX_STALE_RETRIES: Final = 3
"""Attempts per edge when ``put_edge`` loses an ETag race (re-read and re-merge each time)."""


@runtime_checkable
class ModelDeploymentResolver(Protocol):
    async def resolve(self, scope: IdentityScope, event: TelemetryEvent) -> str | None:
        """Canonical model-deployment ID for a ``model_call`` span, or None to skip it."""
        raise NotImplementedError


class DeterministicModelResolver:
    """``cloud:customer:source:model_deployment:model-version``; no catalog lookup."""

    async def resolve(self, scope: IdentityScope, event: TelemetryEvent) -> str | None:
        return deterministic_model_id(event)


class AliasModelResolver:
    """Resolve ``provider/model/version`` through a ``source_native_id`` alias, else fall back."""

    def __init__(self, repository: CatalogRepository) -> None:
        self._repo = repository

    async def resolve(self, scope: IdentityScope, event: TelemetryEvent) -> str | None:
        value = model_alias_value(event)
        if value is not None:
            key = AliasKey(
                alias_source_id=slug(event.source_id.root, "trace"),
                alias_kind="source_native_id",
                alias_value=value,
            )
            found = await self._repo.resolve_alias(scope, key)
            if found is not None:
                return found
        return deterministic_model_id(event)


@dataclass(slots=True)
class ProjectionStats:
    """Counters for observability and tests; never contain event content."""

    entries: int = 0
    non_event: int = 0
    no_candidates: int = 0
    edges_written: int = 0
    edges_unchanged: int = 0
    observations_recorded: int = 0
    observations_replayed: int = 0
    review_items: int = 0
    skipped_out_of_scope: int = 0
    skipped_collision: int = 0
    skipped_unresolved_asset: int = 0
    #: Skipped ``data_source_refs`` by reason (unknown_access, foreign_owner,
    #: not_canonical, wrong_type). Counts only; never a ref value.
    data_access_skipped: dict[str, int] = field(default_factory=dict)
    entities_undiscoverable: int = 0
    entities_created: int = 0
    entities_existing: int = 0
    stale_retries: int = 0
    #: PRP-137 derived-agent drafts (events with ``agent_resolution == "derived"``).
    agent_drafts_created: int = 0
    agent_drafts_existing: int = 0
    agent_undiscoverable_no_domain: int = 0
    agent_draft_out_of_scope: int = 0
    agent_draft_collision: int = 0
    by_rule: dict[str, int] = field(default_factory=dict)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CatalogProjection:
    """Idempotent catalog projection. ``handle`` is the ``SinkHandler`` for ``SINK_CATALOG``."""

    def __init__(
        self,
        *,
        repository: CatalogRepository,
        review_queue: ReviewQueue,
        source: TraceEventSource,
        scope_provider: ScopeProvider,
        model_resolver: ModelDeploymentResolver | None = None,
        quarantine: CandidateQuarantine | None = None,
        clock: Callable[[], datetime] = _utcnow,
        max_stale_retries: int = MAX_STALE_RETRIES,
        quarantine_warn: int = DEFAULT_QUARANTINE_WARN,
        data_access_edges: bool | None = None,
    ) -> None:
        if max_stale_retries < 1:
            raise ValueError("max_stale_retries must be >= 1")
        self._repo = repository
        self._queue = review_queue
        self._source = source
        self._scopes = scope_provider
        self._models = model_resolver or DeterministicModelResolver()
        self.quarantine: CandidateQuarantine = quarantine or InMemoryCandidateQuarantine()
        self._clock = clock
        self._max_attempts = max_stale_retries
        self._warn_at = quarantine_warn
        self._warned = False
        # Kill switch NS_WORKER_CATALOG_DATA_ACCESS_EDGES (default on) unless set explicitly.
        self._data_access = (
            CatalogProjectionSettings().data_access_edges
            if data_access_edges is None
            else data_access_edges
        )
        self.stats = ProjectionStats()

    async def handle(self, entry: OutboxEntry) -> None:
        self.stats.entries += 1
        if entry.kind != "event" or entry.event_kind == "cost":
            self.stats.non_event += 1  # ledger changes and cost events carry no trace spans
            return
        scope = await self._scopes.get()
        if entry.customer_id != scope.customer_id:
            raise ForbiddenError("outbox entry belongs to another customer than the worker scope")
        loaded = await self._source.get_event(entry.customer_id, entry.ref_id)
        if loaded is None:
            # Archive write precedes the outbox entry, so absence is a lag or storage fault: retry.
            raise DependencyTransientError(
                "trace event is not readable yet", reason="trace_event_missing"
            )
        if loaded.agent_resolution == "derived":
            await self._discover_agent(scope, loaded)
        candidates = await self._candidates(scope, loaded, entry.customer_id)
        if not candidates:
            self.stats.no_candidates += 1
            return
        for candidate in candidates:
            await self._apply(scope, candidate, entry.id)

    async def __call__(self, entry: OutboxEntry) -> None:
        await self.handle(entry)

    async def _discover_agent(self, scope: IdentityScope, loaded: LoadedEvent) -> None:
        """Create-if-absent the draft Agent for a derived id; never updates an existing one."""
        event = loaded.event
        if event.domain_id is None:
            self.stats.agent_undiscoverable_no_domain += 1
            return
        if (
            event.cloud != scope.cloud
            or event.customer_id.root != scope.customer_id
            or event.domain_id.root not in scope.allowed_domains
        ):
            self.stats.agent_draft_out_of_scope += 1  # nothing to quarantine: no edge candidate
            self._note_out_of_scope()
            return
        entity = agent_discovery_entity(loaded, format_timestamp(self._clock()))
        if entity is None:
            self.stats.agent_undiscoverable_no_domain += 1
            return
        if await self._repo.get_entity(scope, entity.id) is not None:
            self.stats.agent_drafts_existing += 1
            return
        try:
            await self._repo.create_entity(scope, entity)
            self.stats.agent_drafts_created += 1
        except InvalidSchemaError as exc:
            if exc.reason != ENTITY_ID_TAKEN_REASON:
                raise
            if await self._repo.get_entity(scope, entity.id) is None:
                self.stats.agent_draft_collision += 1  # taken outside this scope
            else:
                self.stats.agent_drafts_existing += 1  # concurrent or earlier create: success

    # ------------------------------------------------------------------ mapping

    async def _candidates(
        self, scope: IdentityScope, loaded: LoadedEvent, customer_id: str
    ) -> list[EdgeCandidate]:
        event = loaded.event
        found: list[EdgeCandidate | None] = []
        if event.span_kind == "model_call":
            found.append(model_call_candidate(loaded, await self._models.resolve(scope, event)))
        elif event.span_kind == "tool_call":
            found.extend(tool_call_candidates(loaded))
        elif event.span_kind == "delegation" and event.trace_id and event.span_id:
            children = await self._source.find_child_spans(
                customer_id, event.trace_id.root, event.span_id.root
            )
            found.extend(delegation_candidate(loaded, child) for child in children)
        elif event.span_kind == "agent_run" and event.trace_id and event.parent_span_id:
            parent = await self._source.find_span(
                customer_id, event.trace_id.root, event.parent_span_id.root
            )
            if parent is not None:
                found.append(delegation_candidate(parent, loaded))
        if self._data_access:
            skipped: dict[str, int] = {}
            found.extend(data_access_candidates(loaded, skipped))
            for reason, count in skipped.items():
                self.stats.data_access_skipped[reason] = (
                    self.stats.data_access_skipped.get(reason, 0) + count
                )
        return [c for c in found if c is not None]

    # ------------------------------------------------------------------ durable write

    async def _apply(self, scope: IdentityScope, candidate: EdgeCandidate, entry_id: str) -> None:
        if (
            candidate.cloud != scope.cloud
            or candidate.customer_id != scope.customer_id
            or candidate.domain_id not in scope.allowed_domains
        ):
            await self._quarantine(candidate, REASON_OUT_OF_SCOPE, entry_id)
            self.stats.skipped_out_of_scope += 1
            self._note_out_of_scope()
            self._maybe_warn()
            return
        now = self._clock()
        if not await self._ensure_entities(scope, candidate, format_timestamp(now)):
            await self._quarantine(candidate, REASON_ENTITY_COLLISION, entry_id)
            self.stats.skipped_collision += 1
            self._maybe_warn()
            return
        if candidate.relation_type in ("reads", "writes") and (
            await self._repo.get_entity(scope, candidate.target_id) is None
        ):
            # Assets are never discovered from telemetry: park the candidate, do not invent one.
            await self._quarantine(candidate, REASON_ASSET_UNRESOLVED, entry_id)
            self.stats.skipped_unresolved_asset += 1
            self._maybe_warn()
            return
        outcome = await self._store_edge(scope, candidate, now)
        if await self._repo.record_observation(scope, outcome.observation):
            self.stats.observations_recorded += 1
        else:
            self.stats.observations_replayed += 1
        if outcome.review_item is not None and await self._queue.enqueue(
            scope, outcome.review_item
        ):
            self.stats.review_items += 1
        self.stats.by_rule[candidate.rule] = self.stats.by_rule.get(candidate.rule, 0) + 1

    async def _quarantine(self, candidate: EdgeCandidate, reason: str, entry_id: str) -> None:
        await self.quarantine.write(
            CandidateQuarantineRecord(
                id=candidate.edge_id,
                reason=reason,
                relation_type=candidate.relation_type,
                source_id=candidate.source_id,
                target_id=candidate.target_id,
                cloud=candidate.cloud,
                customer_id=candidate.customer_id,
                domain_id=candidate.domain_id,
                rule=candidate.rule,
                outbox_entry_id=entry_id,
                quarantined_at=self._clock(),
            )
        )

    def _note_out_of_scope(self) -> None:
        """One structured line at the 1st, 2nd, 4th, 8th... drop (counts only, never an id).

        A connector whose domain the worker cannot read looks healthy while its events vanish
        here (#540); the line makes the drop visible without logging every event.
        """
        total = self.stats.skipped_out_of_scope + self.stats.agent_draft_out_of_scope
        if total & (total - 1):
            return
        _LOG.warning(
            "catalog projection dropped out-of-scope events (worker lacks the event domain)",
            extra={
                "event": "worker.catalog_projection_out_of_scope",
                "out_of_scope_total": total,
                "edge_candidates": self.stats.skipped_out_of_scope,
                "agent_drafts": self.stats.agent_draft_out_of_scope,
            },
        )

    def _maybe_warn(self) -> None:
        skipped = self.stats.skipped_out_of_scope + self.stats.skipped_collision
        if not self._warned and skipped >= self._warn_at:
            self._warned = True
            _LOG.warning(
                "catalog projection quarantined %d candidates (out_of_scope=%d, collision=%d)",
                skipped,
                self.stats.skipped_out_of_scope,
                self.stats.skipped_collision,
            )

    async def _ensure_entities(
        self, scope: IdentityScope, candidate: EdgeCandidate, now_text: str
    ) -> bool:
        """Create-if-absent the endpoints of ``candidate``; never updates an existing entity.

        False when an endpoint id is taken by an entity this scope cannot read (an id collision
        with another domain): the caller quarantines the candidate. Any other failure raises.
        """
        for entity_id in dict.fromkeys(referenced_entity_ids(candidate)):
            if await self._repo.get_entity(scope, entity_id) is not None:
                self.stats.entities_existing += 1
                continue
            entity = build_entity(entity_id, candidate, now_text)
            if entity is None:
                self.stats.entities_undiscoverable += 1
                _LOG.debug("entity type is not discoverable: %s", entity_id.split(":", 4)[3])
                continue
            try:
                await self._repo.create_entity(scope, entity)
                self.stats.entities_created += 1
            except InvalidSchemaError as exc:
                if exc.reason != ENTITY_ID_TAKEN_REASON:
                    raise
                if await self._repo.get_entity(scope, entity_id) is None:
                    return False  # taken outside this scope
                self.stats.entities_existing += 1  # concurrent or earlier create: success
        return True

    async def _store_edge(
        self, scope: IdentityScope, candidate: EdgeCandidate, now: datetime
    ) -> MergeOutcome:
        """Merge into the stored edge and write it; re-read and retry on an ETag race."""
        new_edge = build_edge(candidate, format_timestamp(now))
        attempt = 0
        while True:
            attempt += 1
            existing = await self._repo.get_edge(scope, candidate.edge_id)
            overrides = await self._repo.list_overrides(scope, candidate.edge_id)
            outcome = merge_observation(existing, new_edge, overrides, now)
            try:
                if existing is None:
                    await self._repo.put_edge(scope, outcome.stored, None)
                    self.stats.edges_written += 1
                elif outcome.stored.model_copy(update={"updated_at": existing.updated_at}) == (
                    existing
                ):
                    self.stats.edges_unchanged += 1  # replay: nothing new to store
                else:
                    await self._repo.put_edge(scope, outcome.stored, existing.etag.root)
                    self.stats.edges_written += 1
            except StaleVersionError:
                self.stats.stale_retries += 1
                if attempt >= self._max_attempts:
                    raise
                continue
            return outcome
