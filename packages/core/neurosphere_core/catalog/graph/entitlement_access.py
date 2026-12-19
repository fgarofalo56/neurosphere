"""'Who could access': entitlements back to subjects, beside PRP-73's 'who did' (PRP-119).

One bounded, structured walk with a fixed shape: data asset <- ``entitled_to`` <- workload
identity <- ``runs_as`` <- subject (agent, agent version, tool, service, MCP server). No query
language is generated or executed.

Rules held here (proved in ``packages/core/tests/catalog_could_access``):

* Scope: every asset, identity and subject is read with the caller's ``IdentityScope`` and
  re-fetched through ``get_entity``. What the repository does not return is dropped and never
  counted, named or hinted at. A hidden (steward-rejected) edge is not an entitlement, not a
  ``runs_as`` link and not usage; edges go through ``present_with_latest`` like PRP-73.
* Sensitivity comes from ``effective_sensitivity`` (PRP-120) through the label resolver, so a
  steward value, a mapped customer label and an inferred value all count. Null means unassessed
  and is never read as "none".
* Coverage: only identities whose collection state is ``collected`` or ``partial`` contribute
  rows. Every answer carries the identity counts per collection state, the subjects without a
  run-as identity, the planes collected, how fresh the collection is and the fixed
  ``DATA_PLANE_STATEMENT``. The answer is never "complete": at best it is ``partial``, and with no
  identity collected it is ``not_collected`` with no rows, never an empty "no one".
* A truncated walk says so (``truncated`` and ``truncated_reason``); it is never read as the
  absence of access. Request values can only lower the fixed ceilings.
* ``did`` says whether PRP-73's observed ``reads``/``writes`` edges show the subject (or its
  agent) using the asset inside the window. ``None`` means the usage read was cut short.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Final, Literal

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.common import SensitivityCategory
from neurosphere_contracts.catalog.v1.entitled_to import EntitledToRelation
from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
from neurosphere_contracts.catalog.v1.runs_as import RunsAsRelation
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
)

from neurosphere_core.catalog import rules
from neurosphere_core.catalog.graph.access import AssetSummary
from neurosphere_core.catalog.graph.latest import present_with_latest
from neurosphere_core.catalog.labels import (
    EffectiveSensitivity,
    LabelCoverage,
    LabelResolver,
    PreparedLabels,
    build_coverage,
    effective_sensitivity,
)
from neurosphere_core.catalog.protocol import (
    CatalogEdge,
    CatalogEntity,
    CatalogRepository,
    EdgeFilter,
    EntityFilter,
    PresentedEdge,
)
from neurosphere_core.paging import PageRequest
from neurosphere_core.paging.models import MAX_PAGE_SIZE
from neurosphere_core.scope import IdentityScope

__all__ = [
    "ACCESS_RANK",
    "DATA_PLANE_STATEMENT",
    "MAX_COULD_ASSETS",
    "MAX_COULD_ROWS",
    "CollectionCoverage",
    "CouldAccessEngine",
    "CouldBudget",
    "CouldQuery",
    "CouldResult",
    "CouldRow",
    "CouldTruncatedReason",
    "IdentityState",
    "identity_state",
]

MAX_COULD_ASSETS: Final = 500
"""Assets examined per question; more is reported as ``truncated`` (``max_assets``)."""
MAX_COULD_ROWS: Final = 1000
"""Result rows per question; more is ``truncated`` (``max_rows``)."""
MAX_COULD_ASSET_IDS: Final = 50
MAX_COULD_TIMEOUT_MS: Final = 10_000
MAX_ASSET_PAGES: Final = 10
MAX_EDGE_PAGES: Final = 5
MAX_IDENTITY_PAGES: Final = 5
MAX_SUBJECTS_CHECKED: Final = 200
DEFAULT_DID_WINDOW_DAYS: Final = 30

DATA_PLANE_STATEMENT: Final = (
    "Permissions inside data services (for example database roles, index keys and storage ACLs) "
    "are mostly not collected. This answer lists the role assignments and permission grants "
    "NeuroSphere read, and is partial by design."
)

ACCESS_RANK: Final = {"read": 1, "write": 2, "admin": 3}

CouldTruncatedReason = Literal["max_assets", "max_rows", "max_edges", "timeout_ms"]
IdentityState = Literal["collected", "partial", "not_collected", "failed", "declared_only"]
_STATES: Final[tuple[IdentityState, ...]] = (
    "collected",
    "partial",
    "not_collected",
    "failed",
    "declared_only",
)
_ROW_STATES: Final = frozenset({"collected", "partial"})
_SUBJECT_TYPES: Final = ("agent", "tool", "service", "mcp_server")


class CouldQueryError(ValueError):
    """A request the engine refuses (reason code in ``reason``)."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class CouldBudget(BaseModel):
    """A request budget. It can only lower the fixed server ceilings, never raise them."""

    model_config = ConfigDict(extra="forbid")

    max_assets: Annotated[StrictInt | None, Field(ge=1)] = None
    max_rows: Annotated[StrictInt | None, Field(ge=1)] = None
    timeout_ms: Annotated[StrictInt | None, Field(ge=1)] = None


class CouldQuery(BaseModel):
    """Which assets to look at and which entitlements count. Filters combine with AND."""

    model_config = ConfigDict(extra="forbid")

    asset_ids: list[StrictStr] = Field(default_factory=list)
    classifications: list[StrictStr] | None = None
    sensitivity_categories: list[StrictStr] | None = None
    """Names from the contract vocabulary (``SensitivityCategory``); others fail validation."""
    domain_ids: list[StrictStr] | None = None
    min_access: Literal["read", "write", "admin"] = "read"
    """An entitlement counts when its access is at least this (admin > write > read)."""
    plane: Literal["control", "data", "any"] = "any"
    include_unassessed: StrictBool = False
    did_window_days: Annotated[StrictInt, Field(ge=1, le=365)] = DEFAULT_DID_WINDOW_DAYS
    budget: CouldBudget | None = None

    @field_validator("sensitivity_categories")
    @classmethod
    def _known_categories(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [SensitivityCategory.model_validate(v).root for v in value]


class CouldRow(BaseModel):
    """One entitlement an in-scope subject could use on an in-scope asset, through an identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    asset_id: str
    asset_name: str
    sensitivity_source: str | None
    subject_id: str
    subject_type: str
    subject_name: str
    subject_domain_id: str | None
    identity_id: str
    identity_name: str
    identity_kind: str
    identity_collection: str
    runs_as_edge_id: str
    entitled_to_edge_id: str
    grant_kind: str
    role_or_permission: str
    access: Literal["read", "write", "admin"]
    plane: Literal["control", "data"]
    scope_ref: str | None
    source: str
    first_observed: str
    last_observed: str
    did: bool | None
    """True when observed ``reads``/``writes`` edges show use in the window; None when unknown."""
    did_modes: list[str] = Field(default_factory=list)
    evidence_ids: list[str]


class CollectionCoverage(BaseModel):
    """How much of the entitlement picture was collected. Never read as complete."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["partial", "not_collected"]
    """``not_collected`` when no in-scope identity has collected entitlements (no rows follow)."""
    identities_by_state: dict[str, int]
    subjects_without_identity: int | None
    subjects_checked: int
    subjects_check_truncated: bool
    planes_collected: list[str]
    oldest_collected_at: str | None
    newest_collected_at: str | None
    data_plane_statement: str = DATA_PLANE_STATEMENT


class ScanBound(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_assets: int
    max_rows: int
    timeout_ms: int


class CouldResult(BaseModel):
    """A bounded answer. ``truncated`` is True whenever a bound stopped the walk."""

    model_config = ConfigDict(extra="forbid")

    rows: list[CouldRow]
    assets: list[AssetSummary] = Field(default_factory=list)
    unassessed_assets: list[AssetSummary] | None = None
    unassessed_count: int | None = None
    truncated: bool = False
    truncated_reason: CouldTruncatedReason | None = None
    assets_scanned: Annotated[StrictInt, Field(ge=0)] = 0
    bound: ScanBound
    coverage: CollectionCoverage
    label_coverage: LabelCoverage | None = None


# --------------------------------------------------------------------------- helpers


def _root(value: Any) -> Any:
    while hasattr(value, "root"):
        value = value.root
    return value


def _text(value: Any) -> str | None:
    raw = _root(value)
    return None if raw is None else str(raw)


def _domain_of(entity: CatalogEntity) -> str | None:
    if entity.entity_type == "domain":
        return entity.id
    return _text(getattr(entity, "domain_id", None))


def _name(entity: CatalogEntity) -> str:
    for field_name in ("display_name", "name", "model_name", "deployment_name"):
        value = _text(getattr(entity, field_name, None))
        if value:
            return value
    return entity.id


def _attrs(entity: Any) -> dict[str, Any]:
    raw = _root(getattr(entity, "attributes", None))
    if not isinstance(raw, dict):
        return {}
    return {str(k): _root(v) for k, v in raw.items()}


def identity_state(identity: WorkloadIdentity) -> IdentityState:
    """The collection state of an identity. A declared identity never collected is
    ``declared_only``; a discovered one never collected is ``not_collected``."""
    state = _attrs(identity).get("entitlement_collection")
    if state in ("collected", "partial", "failed"):
        return state
    return "declared_only" if str(_root(identity.discovery)) == "declared" else "not_collected"


def _ended(valid_to: str | None, now: datetime) -> bool:
    if not valid_to:
        return False
    try:
        return rules.parse_timestamp(valid_to) <= now
    except ValueError:
        return False


@dataclass
class _State:
    deadline: float
    max_assets: int
    max_rows: int
    reason: CouldTruncatedReason | None = None
    scanned: int = 0
    entities: dict[str, CatalogEntity | None] = field(default_factory=lambda: {})

    def truncate(self, reason: CouldTruncatedReason) -> None:
        if self.reason is None:
            self.reason = reason


@dataclass(frozen=True)
class _Link:
    """One visible ``runs_as`` link from a subject to an identity."""

    subject: CatalogEntity
    edge_id: str


class CouldAccessEngine:
    """Bounded 'who could' questions over a ``CatalogRepository``."""

    def __init__(
        self,
        repository: CatalogRepository,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        labels: LabelResolver | None = None,
    ) -> None:
        self._repo = repository
        self._clock = clock
        self._now = now
        self._labels = labels

    # ------------------------------------------------------------------ question

    async def who_could(self, scope: IdentityScope, query: CouldQuery) -> CouldResult:
        """Subjects that could use matching in-scope assets. Raises ``CouldQueryError``."""
        if len(query.asset_ids) > MAX_COULD_ASSET_IDS:
            raise CouldQueryError("too_many_assets", f"at most {MAX_COULD_ASSET_IDS} asset ids")
        state = self._state(query.budget)
        bound = ScanBound(
            max_assets=state.max_assets,
            max_rows=state.max_rows,
            timeout_ms=self._timeout_ms(query.budget),
        )
        now = self._now()
        prepared = await self._labels.prepare(scope) if self._labels is not None else None
        categories = (
            None if query.sensitivity_categories is None else set(query.sensitivity_categories)
        )
        classes = None if query.classifications is None else set(query.classifications)
        domains = None if query.domain_ids is None else set(query.domain_ids)

        matched: list[GroundingSource] = []
        unassessed: list[GroundingSource] = []
        values: dict[str, EffectiveSensitivity] = {}
        seen: list[GroundingSource] = []
        async for asset in self._assets(scope, query, state):
            state.scanned += 1
            effective = (
                await prepared.effective(asset)
                if prepared is not None
                else effective_sensitivity(asset)
            )
            values[asset.id] = effective
            seen.append(asset)
            verdict = _verdict(asset, effective, categories, classes, domains)
            if verdict == "match":
                matched.append(asset)
            elif verdict == "unknown":
                unassessed.append(asset)

        rows: list[CouldRow] = []
        links: dict[str, tuple[WorkloadIdentity, list[_Link]] | None] = {}
        window = timedelta(days=query.did_window_days)
        for asset in sorted(matched, key=lambda a: a.id):
            if self._expired(state):
                break
            if not await self._asset_rows(
                scope, asset, values[asset.id], query, state, now, window, links, rows
            ):
                break

        coverage = await self._coverage(scope, query, state, now)
        return CouldResult(
            rows=rows,
            assets=[_summary(a, values[a.id]) for a in matched],
            unassessed_assets=[_summary(a, values[a.id]) for a in unassessed]
            if query.include_unassessed
            else None,
            unassessed_count=len(unassessed) if query.include_unassessed else None,
            truncated=state.reason is not None,
            truncated_reason=state.reason,
            assets_scanned=state.scanned,
            bound=bound,
            coverage=coverage,
            label_coverage=_label_coverage(scope, seen, values, prepared),
        )

    # ------------------------------------------------------------------ bounds

    def _timeout_ms(self, budget: CouldBudget | None) -> int:
        if budget and budget.timeout_ms:
            return min(MAX_COULD_TIMEOUT_MS, budget.timeout_ms)
        return MAX_COULD_TIMEOUT_MS

    def _state(self, budget: CouldBudget | None) -> _State:
        return _State(
            deadline=self._clock() + self._timeout_ms(budget) / 1000.0,
            max_assets=min(MAX_COULD_ASSETS, budget.max_assets)
            if budget and budget.max_assets
            else MAX_COULD_ASSETS,
            max_rows=min(MAX_COULD_ROWS, budget.max_rows)
            if budget and budget.max_rows
            else MAX_COULD_ROWS,
        )

    def _expired(self, state: _State) -> bool:
        if self._clock() >= state.deadline:
            state.truncate("timeout_ms")
            return True
        return False

    # ------------------------------------------------------------------ reads

    async def _entity(
        self, scope: IdentityScope, state: _State, entity_id: str
    ) -> CatalogEntity | None:
        if entity_id not in state.entities:
            state.entities[entity_id] = await self._repo.get_entity(scope, entity_id)
        return state.entities[entity_id]

    async def _assets(
        self, scope: IdentityScope, query: CouldQuery, state: _State
    ) -> AsyncIterator[GroundingSource]:
        if query.asset_ids:
            for asset_id in sorted(set(query.asset_ids)):
                if self._expired(state):
                    return
                if state.scanned >= state.max_assets:
                    state.truncate("max_assets")
                    return
                entity = await self._repo.get_entity(scope, asset_id)
                if isinstance(entity, GroundingSource):
                    yield entity
            return
        flt = EntityFilter(entity_types=["grounding_source"], domain_ids=query.domain_ids)
        cursor: str | None = None
        for _ in range(MAX_ASSET_PAGES):
            if self._expired(state):
                return
            page = await self._repo.list_entities(
                scope, flt, PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor)
            )
            for entity in page.items:
                if not isinstance(entity, GroundingSource):
                    continue
                if state.scanned >= state.max_assets:
                    state.truncate("max_assets")
                    return
                yield entity
            cursor = page.next_cursor
            if cursor is None:
                return
        state.truncate("max_assets")

    async def _present(
        self, scope: IdentityScope, edges: list[CatalogEdge], now: datetime
    ) -> list[tuple[CatalogEdge, PresentedEdge]]:
        if not edges:
            return []
        overrides = await self._repo.list_overrides_for_edges(scope, [e.id for e in edges])
        shown: list[tuple[CatalogEdge, PresentedEdge]] = []
        for edge in edges:
            presented = await present_with_latest(
                self._repo, scope, edge, overrides.get(edge.id, ()), now
            )
            if not presented.hidden:
                shown.append((edge, presented))
        return shown

    async def _edges(
        self,
        scope: IdentityScope,
        state: _State,
        node_id: str,
        direction: Literal["in", "out"],
        relation: Literal["entitled_to", "runs_as", "reads", "writes"],
        now: datetime,
        *,
        relations: list[Any] | None = None,
    ) -> tuple[list[tuple[CatalogEdge, PresentedEdge]], bool]:
        """Presented edges of one node and whether the page cap or deadline cut the read."""
        flt = EdgeFilter(relation_types=relations or [relation])
        found: list[tuple[CatalogEdge, PresentedEdge]] = []
        cursor: str | None = None
        for _ in range(MAX_EDGE_PAGES):
            if self._expired(state):
                return found, True
            page = await self._repo.list_edges_by_node(
                scope, node_id, direction, flt, PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor)
            )
            found.extend(await self._present(scope, sorted(page.items, key=lambda e: e.id), now))
            cursor = page.next_cursor
            if cursor is None:
                return found, False
        return found, True

    async def _identity_links(
        self,
        scope: IdentityScope,
        state: _State,
        identity: WorkloadIdentity,
        now: datetime,
        cache: dict[str, tuple[WorkloadIdentity, list[_Link]] | None],
    ) -> list[_Link]:
        held = cache.get(identity.id)
        if held is not None:
            return held[1]
        edges, cut = await self._edges(scope, state, identity.id, "in", "runs_as", now)
        if cut:
            state.truncate("max_edges")
        links: list[_Link] = []
        for edge, presented in edges:
            if not isinstance(edge, RunsAsRelation):
                continue
            subject = await self._entity(scope, state, presented.source_id)
            if subject is not None:
                links.append(_Link(subject, presented.edge_id))
        cache[identity.id] = (identity, links)
        return links

    async def _usage(
        self,
        scope: IdentityScope,
        state: _State,
        asset_id: str,
        now: datetime,
        window: timedelta,
    ) -> dict[str, set[str]] | None:
        """Actor id -> observed modes in the window; None when the read was cut short."""
        edges, cut = await self._edges(
            scope, state, asset_id, "in", "reads", now, relations=["reads", "writes"]
        )
        if cut:
            return None
        used: dict[str, set[str]] = {}
        since = now - window
        for _edge, presented in edges:
            try:
                seen_at = rules.parse_timestamp(presented.last_observed.root)
            except ValueError:
                continue
            if seen_at < since:
                continue
            mode = "write" if presented.relation_type == "writes" else "read"
            used.setdefault(presented.source_id, set()).add(mode)
        return used

    async def _asset_rows(
        self,
        scope: IdentityScope,
        asset: GroundingSource,
        effective: EffectiveSensitivity,
        query: CouldQuery,
        state: _State,
        now: datetime,
        window: timedelta,
        links: dict[str, tuple[WorkloadIdentity, list[_Link]] | None],
        rows: list[CouldRow],
    ) -> bool:
        """Append the asset's rows; False when the whole question must stop."""
        entitled, cut = await self._edges(scope, state, asset.id, "in", "entitled_to", now)
        if cut:
            state.truncate("max_edges")
        if not entitled:
            return not self._expired(state)
        usage = await self._usage(scope, state, asset.id, now, window)
        floor = ACCESS_RANK[query.min_access]
        for edge, presented in entitled:
            if not isinstance(edge, EntitledToRelation):
                continue
            identity = await self._entity(scope, state, presented.source_id)
            if not isinstance(identity, WorkloadIdentity):
                continue  # out of scope or missing: hidden entirely
            if identity_state(identity) not in _ROW_STATES:
                continue  # counted in coverage, never turned into rows
            edge_end = _text(edge.validity.valid_to)
            chosen = [
                e
                for e in edge.entitlements
                if ACCESS_RANK[e.access] >= floor
                and (query.plane == "any" or e.plane == query.plane)
                and not _ended(_text(e.valid_to) or edge_end, now)
            ]
            if not chosen:
                continue
            for link in await self._identity_links(scope, state, identity, now, links):
                actors = {link.subject.id}
                agent_id = _text(getattr(link.subject, "agent_id", None))
                if agent_id:
                    actors.add(agent_id)
                if usage is None:
                    did: bool | None = None
                    modes: list[str] = []
                else:
                    modes = sorted({m for a in actors for m in usage.get(a, ())})
                    did = bool(modes)
                for ent in chosen:
                    if len(rows) >= state.max_rows:
                        state.truncate("max_rows")
                        return False
                    rows.append(
                        CouldRow(
                            asset_id=asset.id,
                            asset_name=_text(asset.display_name) or asset.id,
                            sensitivity_source=effective.source,
                            subject_id=link.subject.id,
                            subject_type=link.subject.entity_type,
                            subject_name=_name(link.subject),
                            subject_domain_id=_domain_of(link.subject),
                            identity_id=identity.id,
                            identity_name=_text(identity.display_name) or identity.id,
                            identity_kind=str(_root(identity.identity_kind)),
                            identity_collection=identity_state(identity),
                            runs_as_edge_id=link.edge_id,
                            entitled_to_edge_id=presented.edge_id,
                            grant_kind=str(_root(ent.grant_kind)),
                            role_or_permission=_text(ent.role_or_permission) or "",
                            access=ent.access,
                            plane=ent.plane,
                            scope_ref=_text(ent.scope_ref),
                            source=str(_root(ent.source)),
                            first_observed=_text(ent.first_observed) or "",
                            last_observed=_text(ent.last_observed) or "",
                            did=did,
                            did_modes=modes,
                            evidence_ids=[presented.edge_id, link.edge_id, identity.id],
                        )
                    )
        return not self._expired(state)

    # ------------------------------------------------------------------ coverage

    async def _coverage(
        self, scope: IdentityScope, query: CouldQuery, state: _State, now: datetime
    ) -> CollectionCoverage:
        counts: dict[str, int] = dict.fromkeys(_STATES, 0)
        planes: set[str] = set()
        stamps: list[str] = []
        flt = EntityFilter(entity_types=["workload_identity"], domain_ids=query.domain_ids)
        cursor: str | None = None
        identities_cut = False
        for page_no in range(MAX_IDENTITY_PAGES):
            page = await self._repo.list_entities(
                scope, flt, PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor)
            )
            for entity in page.items:
                if not isinstance(entity, WorkloadIdentity):
                    continue
                current = identity_state(entity)
                counts[current] += 1
                if current in _ROW_STATES:
                    attrs = _attrs(entity)
                    raw_planes = attrs.get("entitlement_planes")
                    if isinstance(raw_planes, str):
                        planes.update(p for p in raw_planes.split(",") if p)
                    at = attrs.get("entitlement_collected_at")
                    if isinstance(at, str) and at:
                        stamps.append(at)
            cursor = page.next_cursor
            if cursor is None:
                break
            identities_cut = page_no == MAX_IDENTITY_PAGES - 1
        if identities_cut:
            state.truncate("max_edges")
        without, checked, check_cut = await self._subjects_without_identity(
            scope, query, state, now
        )
        usable = counts["collected"] + counts["partial"]
        return CollectionCoverage(
            state="partial" if usable else "not_collected",
            identities_by_state=counts,
            subjects_without_identity=without,
            subjects_checked=checked,
            subjects_check_truncated=check_cut,
            planes_collected=sorted(planes),
            oldest_collected_at=min(stamps) if stamps else None,
            newest_collected_at=max(stamps) if stamps else None,
        )

    async def _subjects_without_identity(
        self, scope: IdentityScope, query: CouldQuery, state: _State, now: datetime
    ) -> tuple[int | None, int, bool]:
        """In-scope subjects with no visible ``runs_as`` edge (bounded; None when none checked)."""
        flt = EntityFilter(
            entity_types=list(_SUBJECT_TYPES),  # type: ignore[arg-type]
            domain_ids=query.domain_ids,
            lifecycle_statuses=["active"],
        )
        checked = without = 0
        cursor: str | None = None
        while True:
            if self._expired(state):
                return (without if checked else None), checked, True
            page = await self._repo.list_entities(
                scope, flt, PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor)
            )
            for entity in page.items:
                if checked >= MAX_SUBJECTS_CHECKED:
                    return without, checked, True
                checked += 1
                if not await self._has_identity(scope, state, entity, now):
                    without += 1
            cursor = page.next_cursor
            if cursor is None:
                return (without if checked else 0), checked, False

    async def _has_identity(
        self, scope: IdentityScope, state: _State, entity: CatalogEntity, now: datetime
    ) -> bool:
        owners = [entity.id]
        if isinstance(entity, Agent):
            current = _text(entity.current_version_id)
            if current:
                owners.append(current)
        for owner in owners:
            edges, _cut = await self._edges(scope, state, owner, "out", "runs_as", now)
            if edges:
                return True
        return False


# --------------------------------------------------------------------------- predicates

_Verdict = Literal["match", "no_match", "unknown"]


def _verdict(
    asset: GroundingSource,
    effective: EffectiveSensitivity,
    categories: set[str] | None,
    classes: set[str] | None,
    domains: set[str] | None,
) -> _Verdict:
    results: list[_Verdict] = []
    if domains is not None:
        results.append("match" if _domain_of(asset) in domains else "no_match")
    if classes is not None:
        label = effective.classification
        results.append(
            "unknown" if label is None else ("match" if label in classes else "no_match")
        )
    if categories is not None:
        if effective.categories is None:
            results.append("unknown")
        else:
            results.append("match" if effective.categories & categories else "no_match")
    if "no_match" in results:
        return "no_match"
    return "unknown" if "unknown" in results else "match"


def _summary(asset: GroundingSource, effective: EffectiveSensitivity) -> AssetSummary:
    return AssetSummary(
        id=asset.id,
        display_name=_text(asset.display_name) or asset.id,
        domain_id=_domain_of(asset),
        classification=effective.classification or _text(asset.classification),
        residency_region=_text(asset.residency_region),
        contains_personal_data=effective.contains_personal_data,
        sensitivity_categories=None
        if effective.categories is None
        else sorted(effective.categories),
        sensitivity_source=effective.source,
        overridden_labels=list(effective.overridden_labels),
    )


def _label_coverage(
    scope: IdentityScope,
    assets: list[GroundingSource],
    values: dict[str, EffectiveSensitivity],
    prepared: PreparedLabels | None,
) -> LabelCoverage:
    connections = prepared.connections if prepared is not None else ()
    coverage = build_coverage(assets, values.values(), connections, str(scope.cloud))
    if prepared is not None and prepared.degraded:
        degraded = [
            s.model_copy(update={"state": "partial", "reason": "labels_unavailable"})
            if s.state == "connected"
            else s
            for s in coverage.systems
        ]
        coverage = LabelCoverage(systems=tuple(degraded))
    return coverage
