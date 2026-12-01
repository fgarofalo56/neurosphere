"""Undeclared-agent listing and registration completeness (PRP-76 item 4).

Both reads are bounded scans over the repository with the caller's scope (``MAX_SCAN_PAGES`` pages
of ``MAX_PAGE_SIZE``) restricted to the domains where the caller holds ``data.read``; neither
creates a job nor writes anything. A result that hit a bound says so (``truncated``).

* Undeclared agents are the drafts the telemetry projection already creates
  (``lifecycle_status == draft`` and ``attributes.discovered_from == telemetry``). Registered
  (active), deprecated and non-telemetry drafts are absent by construction. Unresolved candidates
  in ``catalog_quarantine`` are not agents yet and are not listed.
* Completeness covers ACTIVE agents only, so drafts nobody registered do not dilute the ratios.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.catalog import (
    CatalogEntity,
    CatalogRepository,
    EdgeFilter,
    EntityFilter,
    parse_timestamp,
)
from neurosphere_core.catalog.repo.documents import dump
from neurosphere_core.catalog.revisions.record import plain
from neurosphere_core.paging import PageRequest
from neurosphere_core.paging.models import MAX_PAGE_SIZE
from neurosphere_core.scope import IdentityScope

from neurosphere_api.catalog.curation.service import Clock
from neurosphere_api.catalog.service import MAX_SCAN_PAGES
from neurosphere_api.catalog.undeclared.models import (
    CompletenessMetric,
    CompletenessMetrics,
    CompletenessResponse,
    UndeclaredAgentsResponse,
    UndeclaredAgentView,
)

__all__ = [
    "BASIS_CAPABILITY_TAGS",
    "BASIS_OWNER",
    "BASIS_VERSION_LABEL",
    "DISCOVERED_FROM",
    "MAX_ROWS",
    "REASON_CAPABILITIES_ABSENT",
    "REASON_SEMVER_ABSENT",
    "UndeclaredService",
]

#: ``attributes.discovered_from`` written by the telemetry projection
#: (``neurosphere_workers.projections.catalog.discovery.DISCOVERED_FROM``); not imported because
#: the API does not depend on the workers package.
DISCOVERED_FROM: Final = "telemetry"
MAX_ROWS: Final = 500
"""Most undeclared rows one response carries; more sets ``truncated``."""
REASON_CAPABILITIES_ABSENT: Final = "agent_capabilities_field_absent"
REASON_SEMVER_ABSENT: Final = "agent_version_semver_field_absent"
REASON_OWNER_ABSENT: Final = "owned_by_relation_unavailable"
BASIS_OWNER: Final = "The agent has at least one owned_by edge that is in force (not ended)."
BASIS_VERSION_LABEL: Final = (
    "The agent has at least one AgentVersion linked by agent_id with a non-null semver. "
    "The Agent entity itself carries no version field."
)
BASIS_CAPABILITY_TAGS: Final = "The agent declares at least one capability."
BASIS_ALL_THREE: Final = "The agent satisfies the owner, version label and capability tags metrics."

_MAX_DOMAIN_FILTER: Final = 100


def agent_fields() -> Mapping[str, Any]:
    """Field names of the ``Agent`` contract (a seam the tests replace)."""
    return Agent.model_fields


def agent_version_fields() -> Mapping[str, Any]:
    """Field names of the ``AgentVersion`` contract (a seam the tests replace)."""
    return AgentVersion.model_fields


def _unavailable(reason: str, basis: str) -> CompletenessMetric:
    return CompletenessMetric(status="unavailable", basis=basis, reason=reason)


def _available(count: int, total: int, basis: str) -> CompletenessMetric:
    ratio = round(count / total, 4) if total else None
    return CompletenessMetric(status="available", count=count, ratio=ratio, basis=basis)


class UndeclaredService:
    """Read-only scans; scope always comes from the server identity."""

    def __init__(self, repository: CatalogRepository, clock: Clock) -> None:
        self._repo = repository
        self._clock = clock

    # -- shared scan helpers ---------------------------------------------------------------

    def readable_domains(self, scope: IdentityScope) -> frozenset[str]:
        held = domains_with_permission(scope, Permission.DATA_READ, now=self._clock())
        return held & frozenset(scope.allowed_domains)

    def _entity_filter(
        self,
        entity_type: str,
        domains: frozenset[str],
        lifecycle: list[str] | None,
    ) -> EntityFilter:
        narrowed = sorted(domains) if len(domains) <= _MAX_DOMAIN_FILTER else None
        return EntityFilter(
            entity_types=[entity_type],  # type: ignore[list-item]
            domain_ids=narrowed,
            lifecycle_statuses=lifecycle,  # type: ignore[arg-type]
        )

    async def _scan(
        self,
        scope: IdentityScope,
        entity_type: str,
        domains: frozenset[str],
        lifecycle: list[str] | None,
    ) -> tuple[list[tuple[CatalogEntity, dict[str, Any]]], bool]:
        """Entities of one type in ``domains`` (bounded pages). Returns ``(rows, truncated)``."""
        if not domains:
            return [], False
        flt = self._entity_filter(entity_type, domains, lifecycle)
        rows: list[tuple[CatalogEntity, dict[str, Any]]] = []
        cursor: str | None = None
        for _ in range(MAX_SCAN_PAGES):
            page = await self._repo.list_entities(
                scope, flt, PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor)
            )
            for entity in page.items:
                body = dump(entity)
                if str(body.get("domain_id")) in domains:
                    rows.append((entity, body))
            cursor = page.next_cursor
            if cursor is None:
                return rows, False
        return rows, True

    # -- undeclared agents -----------------------------------------------------------------

    async def undeclared(
        self, scope: IdentityScope, domain_id: str | None
    ) -> UndeclaredAgentsResponse:
        domains = self.readable_domains(scope)
        if domain_id is not None:
            domains = domains & {domain_id}
        scanned, truncated = await self._scan(scope, "agent", domains, ["draft"])
        drafts = [
            (entity, body)
            for entity, body in scanned
            if (body.get("attributes") or {}).get("discovered_from") == DISCOVERED_FROM
        ]
        drafts.sort(key=lambda pair: pair[0].id)
        if len(drafts) > MAX_ROWS:
            drafts = drafts[:MAX_ROWS]
            truncated = True
        items: list[UndeclaredAgentView] = []
        for entity, body in drafts:
            first, last, edges_truncated = await self._seen(scope, entity.id)
            truncated = truncated or edges_truncated
            rule = (body.get("attributes") or {}).get("discovery_rule")
            items.append(
                UndeclaredAgentView(
                    entity_id=entity.id,
                    display_name=str(body.get("display_name", "")),
                    domain_id=str(body["domain_id"]),
                    discovery_rule=rule if isinstance(rule, str) else None,
                    first_seen=first,
                    last_seen=last,
                    etag=entity.etag.root,
                    version=int(plain(entity.version)),
                )
            )
        return UndeclaredAgentsResponse(
            items=items,
            total=len(items),
            truncated=truncated,
            scanned=len(drafts),
            max_scan_pages=MAX_SCAN_PAGES,
        )

    async def _seen(
        self, scope: IdentityScope, agent_id: str
    ) -> tuple[str | None, str | None, bool]:
        """Oldest first_observed and newest last_observed over the agent's edges (bounded)."""
        firsts: list[tuple[datetime, str]] = []
        lasts: list[tuple[datetime, str]] = []
        cursor: str | None = None
        for _ in range(MAX_SCAN_PAGES):
            edges = await self._repo.list_edges_by_node(
                scope,
                agent_id,
                "both",
                EdgeFilter(),
                PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor),
            )
            for edge in edges.items:
                first, last = edge.first_observed.root, edge.last_observed.root
                firsts.append((parse_timestamp(first), first))
                lasts.append((parse_timestamp(last), last))
            cursor = edges.next_cursor
            if cursor is None:
                return (
                    min(firsts)[1] if firsts else None,
                    max(lasts)[1] if lasts else None,
                    False,
                )
        return (min(firsts)[1] if firsts else None, max(lasts)[1] if lasts else None, True)

    # -- completeness ----------------------------------------------------------------------

    async def completeness(self, scope: IdentityScope) -> CompletenessResponse:
        domains = self.readable_domains(scope)
        agents, truncated = await self._scan(scope, "agent", domains, ["active"])
        total = len(agents)

        capabilities_ok = "capabilities" in agent_fields()
        semver_ok = "semver" in agent_version_fields() and "agent_id" in agent_version_fields()

        versioned: set[str] = set()
        if semver_ok:
            versions, versions_truncated = await self._scan(scope, "agent_version", domains, None)
            truncated = truncated or versions_truncated
            for _entity, body in versions:
                if body.get("semver") is not None and isinstance(body.get("agent_id"), str):
                    versioned.add(str(body["agent_id"]))

        owner_count = version_count = tag_count = all_count = 0
        for entity, body in agents:
            has_owner, owner_truncated = await self._has_owner(scope, entity.id)
            truncated = truncated or owner_truncated
            has_version = entity.id in versioned
            has_tags = bool(body.get("capabilities")) if capabilities_ok else False
            owner_count += has_owner
            version_count += has_version
            tag_count += has_tags
            all_count += has_owner and has_version and has_tags

        owner = _available(owner_count, total, BASIS_OWNER)
        version = (
            _available(version_count, total, BASIS_VERSION_LABEL)
            if semver_ok
            else _unavailable(REASON_SEMVER_ABSENT, BASIS_VERSION_LABEL)
        )
        tags = (
            _available(tag_count, total, BASIS_CAPABILITY_TAGS)
            if capabilities_ok
            else _unavailable(REASON_CAPABILITIES_ABSENT, BASIS_CAPABILITY_TAGS)
        )
        if semver_ok and capabilities_ok:
            everything = _available(all_count, total, BASIS_ALL_THREE)
        else:
            reason = REASON_SEMVER_ABSENT if not semver_ok else REASON_CAPABILITIES_ABSENT
            everything = _unavailable(reason, BASIS_ALL_THREE)
        return CompletenessResponse(
            total=total,
            metrics=CompletenessMetrics(
                owner=owner, version_label=version, capability_tags=tags, all_three=everything
            ),
            ratio=everything.ratio,
            truncated=truncated,
            scanned=total,
            max_scan_pages=MAX_SCAN_PAGES,
        )

    async def _has_owner(self, scope: IdentityScope, agent_id: str) -> tuple[bool, bool]:
        """``(has an in-force owned_by edge, scan hit the bound without finding one)``."""
        now = self._clock()
        cursor: str | None = None
        for _ in range(MAX_SCAN_PAGES):
            edges = await self._repo.list_edges_by_node(
                scope,
                agent_id,
                "out",
                EdgeFilter(relation_types=["owned_by"]),
                PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor),
            )
            for edge in edges.items:
                ends = edge.validity.valid_to
                if ends is None or parse_timestamp(ends.root) > now:
                    return True, False
            cursor = edges.next_cursor
            if cursor is None:
                return False, False
        return False, True
