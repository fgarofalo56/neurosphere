"""Build a bounded ``LineageEdgeExport`` from presented ``reads``/``writes`` edges (PRP-121 item 3).

Only edges whose source is an in-scope ``agent``/``agent_version`` and whose target is an in-scope
``grounding_source`` with an external reference for the target system are exported. Presented
lineage decides: a curated reject (``hidden``) is never exported; ``inferred`` edges only with
``include_inferred``; ``asserted`` and ``curated`` by default. Nothing crosses clouds: an endpoint
whose cloud differs from the domain's is skipped. At most ``MAX_EXPORT_EDGES`` edges (the contract
cap), in a deterministic order; the ``export_id`` is derived from the digest of the edges, so the
same edge set always yields the same id and digest.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal

from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
from neurosphere_contracts.catalog.v1.lineage_edge_export import (
    LineageEdgeExport,
    LineageEdgeExportEdge,
)

from neurosphere_core.catalog.labels import normalise_asset_ref
from neurosphere_core.catalog.protocol import (
    MAX_EDGES_PER_OVERRIDE_BATCH,
    CatalogEdge,
    CatalogRepository,
    EdgeFilter,
)
from neurosphere_core.catalog.rules import format_timestamp, present_edge
from neurosphere_core.paging import PageRequest
from neurosphere_core.paging.models import MAX_PAGE_SIZE
from neurosphere_core.scope import IdentityScope

__all__ = [
    "EXPORT_RELATIONS",
    "MAX_EXPORT_EDGES",
    "TARGET_ENTITY_TYPES",
    "ExportBudget",
    "ExportBuild",
    "TargetSystem",
    "build_export",
    "edges_digest",
    "export_digest",
]

TargetSystem = Literal["purview", "unity_catalog"]
MAX_EXPORT_EDGES: Final = 500
MAX_EVIDENCE: Final = 20
EXPORT_RELATIONS: Final = ("reads", "writes")
#: target system -> the ``TargetRef.entity_type`` of its ``lineage_push`` intents. Used by no
#: other action kind (``TARGET_KIND_CONNECTORS`` overrides apply to every kind).
TARGET_ENTITY_TYPES: Final[Mapping[str, str]] = {
    "unity_catalog": "unity_lineage",
    "purview": "purview_lineage",
}
_SOURCE_TYPES: Final = frozenset({"agent", "agent_version"})


@dataclass(frozen=True, slots=True)
class ExportBudget:
    """Bounds of one build: pages of domain edges and endpoint reads."""

    max_pages: int = 4
    max_entity_reads: int = 1000


@dataclass(slots=True)
class ExportBuild:
    """The export (``None`` when no edge qualifies) and why other edges were left out."""

    export: LineageEdgeExport | None
    digest: str | None
    skipped: dict[str, int] = field(default_factory=dict)
    #: More edges qualified than one export holds, or a bound stopped the read.
    truncated: bool = False

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1


def _type_of(canonical_id: str) -> str | None:
    parts = canonical_id.split(":")
    return parts[3] if len(parts) >= 5 else None


def _cloud_of(canonical_id: str) -> str:
    return canonical_id.split(":", 1)[0]


def _root(value: Any) -> Any:
    while hasattr(value, "root"):
        value = value.root
    return value


def edges_digest(
    cloud: str, customer_id: str, domain_id: str, target_system: str, edges: list[dict[str, Any]]
) -> str:
    body = {
        "cloud": cloud,
        "customer_id": customer_id,
        "domain_id": domain_id,
        "target_system": target_system,
        "edges": edges,
    }
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def export_digest(export: LineageEdgeExport) -> str:
    """Digest of everything but ``export_id`` and ``generated_at`` (stable across rebuilds)."""
    doc = export.model_dump(mode="json")
    return edges_digest(
        doc["cloud"], doc["customer_id"], doc["domain_id"], doc["target_system"], doc["edges"]
    )


async def build_export(
    repo: CatalogRepository,
    scope: IdentityScope,
    domain_id: str,
    target_system: TargetSystem,
    *,
    now: datetime,
    include_inferred: bool = False,
    budget: ExportBudget | None = None,
) -> ExportBuild:
    limits = budget or ExportBudget()
    out = ExportBuild(export=None, digest=None)
    cloud = _cloud_of(domain_id)
    stored: list[CatalogEdge] = []
    cursor: str | None = None
    for _ in range(limits.max_pages):
        page = await repo.list_edges_by_domain(
            scope,
            domain_id,
            EdgeFilter(relation_types=list(EXPORT_RELATIONS)),
            PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor),
        )
        stored.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    else:
        out.truncated = cursor is not None

    candidates = [
        e
        for e in stored
        if _root(e.relation_type) in EXPORT_RELATIONS
        and _type_of(e.source_id) in _SOURCE_TYPES
        and _type_of(e.target_id) == "grounding_source"
    ]
    out.skipped["not_agent_data_edge"] = len(stored) - len(candidates)
    overrides: dict[str, Any] = {}
    for start in range(0, len(candidates), MAX_EDGES_PER_OVERRIDE_BATCH):
        chunk = [e.id for e in candidates[start : start + MAX_EDGES_PER_OVERRIDE_BATCH]]
        overrides.update(await repo.list_overrides_for_edges(scope, chunk))

    entities: dict[str, Any] = {}
    reads = 0

    async def entity(entity_id: str) -> Any:
        nonlocal reads
        if entity_id not in entities:
            if reads >= limits.max_entity_reads:
                out.truncated = True
                return None
            reads += 1
            entities[entity_id] = await repo.get_entity(scope, entity_id)
        return entities[entity_id]

    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for edge in candidates:
        presented = present_edge(edge, overrides.get(edge.id, ()), now)
        if presented.hidden:
            out.skip("hidden")
            continue
        if presented.status == "inferred" and not include_inferred:
            out.skip("inferred_excluded")
            continue
        if _cloud_of(edge.source_id) != cloud or _cloud_of(edge.target_id) != cloud:
            out.skip("cross_cloud")
            continue
        source, target = await entity(edge.source_id), await entity(edge.target_id)
        if source is None or target is None:
            out.skip("out_of_scope")
            continue
        if not isinstance(target, GroundingSource):
            out.skip("not_agent_data_edge")
            continue
        ref = normalise_asset_ref(target_system, _root(target.resource_ref))
        if ref is None:
            out.skip("no_external_ref")
            continue
        relation = str(_root(edge.relation_type))
        key = (edge.source_id, edge.target_id, relation)
        evidence = sorted(set(presented.evidence_ids))[:MAX_EVIDENCE]
        previous = rows.get(key)
        if previous is not None:
            # Two stored edges for one triple: keep the stronger status, union the evidence.
            evidence = sorted(set(previous["evidence_ids"]) | set(evidence))[:MAX_EVIDENCE]
        rows[key] = {
            "source_id": edge.source_id,
            "target_id": edge.target_id,
            "relation_type": relation,
            "external_target_ref": ref,
            "status": _stronger(previous["status"] if previous else None, presented.status),
            "evidence_ids": evidence,
        }

    ordered = [rows[k] for k in sorted(rows)]
    if len(ordered) > MAX_EXPORT_EDGES:
        out.truncated = True
        ordered = ordered[:MAX_EXPORT_EDGES]
    if not ordered:
        return out
    customer = scope.customer_id
    edges = [LineageEdgeExportEdge.model_validate(r).model_dump(mode="json") for r in ordered]
    digest = edges_digest(cloud, customer, domain_id, target_system, edges)
    export = LineageEdgeExport.model_validate(
        {
            "schema_version": "1.0.0",
            "export_id": f"lx-{digest[:32]}",
            "cloud": cloud,
            "customer_id": customer,
            "domain_id": domain_id,
            "target_system": target_system,
            "edges": edges,
            "generated_at": format_timestamp(now),
        }
    )
    out.export, out.digest = export, digest
    return out


_RANK: Final = {"inferred": 0, "asserted": 1, "curated": 2}


def _stronger(a: str | None, b: str) -> str:
    return b if a is None or _RANK.get(b, 0) >= _RANK.get(a, 0) else a
