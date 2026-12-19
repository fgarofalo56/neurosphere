"""Label projection (PRP-120 item 4): ``LabelRun`` in, ``external_labels`` and lineage edges out.

``LabelProjection`` implements both core ports for one run of one label connector config:

* ``targets()``: the normalised ``resource_ref`` of the in-scope grounding sources (the runner's
  scoped read view, at most ``CANDIDATES``). Matching is by reference only, never by name.
* ``record(run)``: for each in-scope source whose reference the run observed, set the system's
  ``external_labels`` (only when they changed: the stored ``observed_at`` of an unchanged label set
  is kept). A source ABSENT from the run loses its labels of that system only when the run read the
  whole listing (``labels_complete``); a truncated, failed or empty read changes nothing. Labels of
  other systems and every other field are untouched: ``sensitivity_categories`` and
  ``classification`` are never written (precedence is computed at read time).
* Lineage between two MATCHED assets becomes an ``inferred`` ``depends_on`` edge (provenance
  ``import``, evidence a digest of the two references). An asset that matched nothing creates no
  entity and no edge; it is counted by the connector only. Edges are never end-dated: the runner
  sinks give no way to enumerate what this projection wrote before, so a removed lineage link keeps
  its last observation time and a steward can reject it (follow-up issue).

Every write goes through the runner sinks (tenancy checked, lease fenced, audited, governed).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Final

from neurosphere_connector import BindingEnvironment
from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
from neurosphere_core.catalog.labels import (
    MAX_TARGETS_PER_RUN,
    AssetObservation,
    LabelRun,
    normalise_asset_ref,
)
from neurosphere_core.catalog.rules import format_timestamp
from neurosphere_core.errors import StaleVersionError

__all__ = [
    "CANDIDATES",
    "EDGE_SOURCE_SEGMENT",
    "LABEL_CAP",
    "MAX_CONFLICT_RETRIES",
    "LabelProjection",
    "lineage_edge_id",
]

CANDIDATES: Final = 500
LABEL_CAP: Final = 32
MAX_CONFLICT_RETRIES: Final = 3
EDGE_SOURCE_SEGMENT: Final = "labels"
_log = logging.getLogger("neurosphere_workers.projections.labels")


def _root(value: Any) -> Any:
    while hasattr(value, "root"):
        value = value.root
    return value


def lineage_edge_id(cloud: str, customer: str, source_id: str, target_id: str) -> str:
    """One ``depends_on`` edge per (dependent, upstream) pair."""
    digest = hashlib.sha256(f"depends_on|{source_id}|{target_id}".encode()).hexdigest()[:24]
    return f"{cloud}:{customer}:{EDGE_SOURCE_SEGMENT}:depends_on:{digest}"


def _label_dicts(asset: AssetObservation, system: str, observed: datetime) -> list[dict[str, Any]]:
    stamp = format_timestamp(observed)
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for label in asset.labels:
        seen.setdefault(
            (label.label_kind, label.label_id),
            {
                "system": system,
                "label_kind": label.label_kind,
                "label_id": label.label_id,
                "label_name": label.label_name,
                "source_asset_ref": asset.asset_ref,
                "observed_at": stamp,
            },
        )
    return [seen[key] for key in sorted(seen)]


def _identity(label: Mapping[str, Any]) -> tuple[Any, ...]:
    """What makes two labels the same fact: everything but when it was observed."""
    return (
        label["system"],
        label["label_kind"],
        label["label_id"],
        label["label_name"],
        label.get("source_asset_ref"),
    )


class LabelProjection:
    """Both label ports for one run; built per run by the binding."""

    def __init__(self, env: BindingEnvironment, system: str) -> None:
        self._env = env
        self._system = system
        self._by_ref: dict[str, list[GroundingSource]] | None = None
        self.counters: dict[str, int] = {"label_write_conflict": 0, "labels_capped": 0}

    async def _sources(self) -> dict[str, list[GroundingSource]]:
        if self._by_ref is None:
            found = await self._env.catalog.list_entities(
                entity_type="grounding_source", limit=CANDIDATES
            )
            by_ref: dict[str, list[GroundingSource]] = {}
            for entity in found:
                if not isinstance(entity, GroundingSource):
                    continue
                if _root(entity.lifecycle_status) == "retired":
                    continue
                ref = normalise_asset_ref(self._system, _root(entity.resource_ref))
                if ref is not None:
                    by_ref.setdefault(ref, []).append(entity)
            self._by_ref = by_ref
        return self._by_ref

    # -- LabelTargetSource ---------------------------------------------------------------

    async def targets(self) -> Sequence[str]:
        return sorted(await self._sources())[:MAX_TARGETS_PER_RUN]

    # -- LabelObservationSink --------------------------------------------------------------

    async def record(self, run: LabelRun) -> None:
        if run.system != self._system:
            return  # another system's run is never applied through this binding
        sinks = self._env.sinks
        if sinks.update_fields is None:
            return
        sources = await self._sources()
        observed = {a.asset_ref: a for a in run.assets}
        for ref, entities in sources.items():
            asset = observed.get(ref)
            if asset is None and not run.labels_complete:
                continue  # not read this run: keep what is stored
            for entity in entities:
                await self._apply(entity, ref, asset, run)
        if run.lineage and sinks.upsert_edges is not None:
            await self._lineage(sources, run)

    async def _apply(
        self, entity: GroundingSource, ref: str, asset: AssetObservation | None, run: LabelRun
    ) -> None:
        sinks = self._env.sinks
        assert sinks.update_fields is not None
        current = entity
        for _ in range(MAX_CONFLICT_RETRIES):
            stored = [lb.model_dump(mode="json") for lb in (current.external_labels or [])]
            others = [lb for lb in stored if lb["system"] != self._system]
            mine_old = [lb for lb in stored if lb["system"] == self._system]
            mine_new = _label_dicts(asset, self._system, run.observed_at) if asset else []
            if {_identity(lb) for lb in mine_old} == {_identity(lb) for lb in mine_new}:
                return  # unchanged: nothing is written, observed_at is kept
            room = LABEL_CAP - len(others)
            if len(mine_new) > room:
                self.counters["labels_capped"] += 1
                mine_new = mine_new[: max(room, 0)]
            try:
                await sinks.update_fields.update_fields(
                    entity_id=current.id,
                    fields={"external_labels": [*others, *mine_new]},
                    expected_etag=str(_root(current.etag)),
                )
                return
            except StaleVersionError:
                fresh = await self._env.catalog.get_entity(current.id)
                if not isinstance(fresh, GroundingSource):
                    return
                current = fresh
        self.counters["label_write_conflict"] += 1
        _log.warning("label write conflict", extra={"event": "labels.write_conflict"})

    async def _lineage(self, sources: Mapping[str, list[GroundingSource]], run: LabelRun) -> None:
        sinks = self._env.sinks
        assert sinks.upsert_edges is not None
        stamp = format_timestamp(run.observed_at)
        for flow in run.lineage:
            ups, downs = sources.get(flow.from_ref), sources.get(flow.to_ref)
            if not ups or not downs:
                continue  # an unmatched end: counted by the connector, nothing is created
            for up in ups:
                for down in downs:
                    if up.id == down.id:
                        continue
                    await sinks.upsert_edges.upsert(
                        self._edge(down, up, flow.from_ref, flow.to_ref, stamp)
                    )

    def _edge(
        self, dependent: GroundingSource, upstream: GroundingSource, a: str, b: str, stamp: str
    ) -> Mapping[str, object]:
        cloud, customer = str(_root(dependent.cloud)), str(_root(dependent.customer_id))
        evidence = hashlib.sha256(f"{a}|{b}".encode()).hexdigest()[:16]
        return {
            "schema_version": "1.0.0",
            "id": lineage_edge_id(cloud, customer, dependent.id, upstream.id),
            "relation_type": "depends_on",
            "version": 1,
            "etag": "pending",
            "source_id": dependent.id,
            "target_id": upstream.id,
            "cloud": cloud,
            "customer_id": customer,
            "domain_id": str(_root(dependent.domain_id)),
            "provenance": {
                "method": "import",
                "source_id": self._env.config_id,
                "recorded_at": stamp,
            },
            "evidence_ids": [f"{self._system}:lineage:{evidence}"],
            "security_evidence_ids": [],
            "confidence": 0.7,
            "first_observed": stamp,
            "last_observed": stamp,
            "validity": {"valid_from": stamp, "valid_to": None},
            "status": "inferred",
            "lock": {"locked": False},
            "created_at": stamp,
            "updated_at": stamp,
        }
