"""PRP-119 item 2: catalog reader + rules + role runner, in process on the in-memory catalog.

Proves the unused and excess-write findings (and their absence without activity evidence) end to
end through ``DetectionRunner`` into the in-memory recommendation store. It does NOT prove a
Cosmos catalog, the aggregates container or real PRP-118 entitlement data (OPEN).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.aggregates import (
    AggregateWindow,
    SubjectPoint,
    aggregate_doc_id,
    format_bucket,
)
from neurosphere_core.aggregates.subject import SubjectKind, SubjectLookup
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.paging.models import MAX_PAGE_SIZE
from neurosphere_core.recommendations import InMemoryRecommendationStore
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.detections.over_privilege import build_over_privilege_rules
from neurosphere_workers.detections.role import DetectionRunner
from neurosphere_workers.detections.settings import DetectionSettings

NS = "acme"
D1 = f"commercial:{NS}:neurosphere:domain:d1"
NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
VALID = Path(__file__).resolve().parents[4] / "packages/contracts/schemas/catalog/v1/examples/valid"
STAMP = "2026-12-01T08:00:00Z"
AGENT = f"commercial:{NS}:foundry:agent:bot"
VERSION = f"commercial:{NS}:foundry:agent_version:bot/v1"
ASSET = f"commercial:{NS}:foundry:grounding_source:idx"
IDENT = f"commercial:{NS}:entra:workload_identity:wi-1"


def _scope() -> IdentityScope:
    contract = ContractScope.model_validate(
        {
            "schema_version": "1.0.0",
            "cloud": "commercial",
            "customer_id": NS,
            "principal": {
                "principal_id": f"commercial:{NS}:entra:person:psn_0123456789abcdef",
                "principal_pseudonym": "p-7f3a9c21",
                "principal_kind": "user",
            },
            "roles": [{"role": "domain_steward", "domain_ids": [D1]}],
            "allowed_domains": [D1],
            "allowed_resources": [],
            "policy_version": "v1",
            "derived_at": "2026-10-10T00:00:00Z",
            "scope_hash": "sha256:" + hashlib.sha256(b"scope").hexdigest(),
        }
    )
    return IdentityScope._from_verified_contract(contract)  # pyright: ignore[reportPrivateUsage]


def _example(name: str) -> dict[str, Any]:
    return json.loads((VALID / name).read_text(encoding="utf-8"))


def _entity(name: str, **over: Any) -> Any:
    raw = _example(name)
    raw.update(customer_id=NS, domain_id=D1, version=1, etag="e", **over)
    return parse_entity(raw)


def _edge(name: str, edge_id: str, source: str, target: str, **over: Any) -> Any:
    raw = _example(name)
    raw.update(
        id=edge_id,
        source_id=source,
        target_id=target,
        customer_id=NS,
        domain_id=D1,
        version=1,
        etag="e",
        first_observed=STAMP,
        last_observed=STAMP,
    )
    raw.update(over)
    return parse_edge(raw)


class Metrics:
    """Subject points exist only for the keys it was given."""

    def __init__(self, *keys: str) -> None:
        self._keys = set(keys)

    async def latest_subject_points(
        self,
        customer_id: str,
        domain_id: str,
        kind: SubjectKind,
        keys: Sequence[str],
        window: AggregateWindow,
    ) -> SubjectLookup:
        start = format_bucket(window.start)
        points = {
            k: SubjectPoint(
                id=aggregate_doc_id(customer_id, domain_id, "subject", "hour", start, k),
                customer_id=customer_id,
                domain_id=domain_id,
                grain="hour",
                bucket_start=start,
                series_key=k,
                complete=True,
                subject_kind=kind,
                subject_key=k,
                event_count=3,
                missing_duration_count=0,
                unknown_outcome_count=0,
            )
            for k in keys
            if k in self._keys
        }
        return SubjectLookup(points=points)

    async def newest_subject_points(
        self, customer_id: str, domain_id: str, window: AggregateWindow, limit: int
    ) -> SubjectLookup:
        return SubjectLookup(points={})


async def _world(used_edge: Any | None) -> InMemoryCatalogRepository:
    repo = InMemoryCatalogRepository()
    scope = _scope()
    attrs = {"entitlement_collection": "collected", "entitlement_collected_at": STAMP}
    ident = _entity(
        "workload_identity.managed-identity-user.json",
        id=IDENT,
        client_id=None,
        resource_id=None,
        discovery="discovered",
        attributes=attrs,
    )
    entities = [
        _entity("agent.minimal-and-typical.json", id=AGENT, current_version_id=VERSION),
        _entity(
            "agent_version.minimal-and-typical.json", id=VERSION, agent_id=AGENT, approval=None
        ),
        _entity("grounding_source.external-labels.json", id=ASSET, resource_ref=None),
        ident,
    ]
    for entity in entities:
        await repo.create_entity(scope, entity)
    runs = _edge("runs_as.agent-version.json", f"commercial:{NS}:entra:runs_as:r1", VERSION, IDENT)
    ent = _edge(
        "entitled_to.two-entitlements.json", f"commercial:{NS}:entra:entitled_to:e1", IDENT, ASSET
    )
    for edge in (runs, ent, used_edge):
        if edge is not None:
            await repo.put_edge(scope, edge, None)
    return repo


def _reads() -> Any:
    return _edge(
        "reads.inferred.json",
        f"commercial:{NS}:neurosphere:reads:u1",
        AGENT,
        ASSET,
        last_observed="2026-12-10T00:00:00Z",
    )


async def _tick(repo: InMemoryCatalogRepository, metrics: Metrics | None) -> dict[str, list[str]]:
    async def scope() -> IdentityScope:
        return _scope()

    rules = build_over_privilege_rules(
        repo,
        scope,
        [D1],
        metrics=metrics,
        customer_id=NS,
        window_days=30,
        max_identities=100,
    )
    store = InMemoryRecommendationStore()
    runner = DetectionRunner(
        rules=rules,
        store=store,
        cloud="commercial",
        customer_id=NS,
        domain_id=D1,
        interval_seconds=3600.0,
        clock=lambda: NOW,
    )
    summary = await runner.tick()
    assert summary.rules_failed == 0
    page = await store.list(_scope(), D1)
    kinds: dict[str, list[str]] = {}
    for rec in page.items:
        doc = rec.model_dump(mode="json")
        kinds.setdefault(doc["kind"], []).append(doc["subject_ids"][0])
    return kinds


async def test_entitlement_with_no_observed_use_and_activity_is_unused() -> None:
    repo = await _world(None)
    kinds = await _tick(repo, Metrics(f"agent:{AGENT}"))
    assert kinds == {"unused_entitlement": [VERSION]}


async def test_no_telemetry_means_no_finding() -> None:
    repo = await _world(None)
    assert await _tick(repo, Metrics()) == {}
    assert await _tick(repo, None) == {}


async def test_reads_only_with_admin_entitlement_is_excess_write() -> None:
    repo = await _world(_reads())
    kinds = await _tick(repo, Metrics(f"agent:{AGENT}"))
    assert kinds == {"excess_write_entitlement": [VERSION]}


async def test_cut_usage_read_never_reports_unused() -> None:
    # More observed edges at the asset than one page holds: the usage read is cut, so absence
    # of use is unknown and no unused (or excess-write) finding may come out of it.
    repo = await _world(None)
    for n in range(MAX_PAGE_SIZE + 1):
        edge = _edge(
            "reads.inferred.json",
            f"commercial:{NS}:neurosphere:reads:old{n}",
            AGENT,
            ASSET,
            last_observed="2025-01-01T00:00:00Z",
        )
        await repo.put_edge(_scope(), edge, None)
    assert await _tick(repo, Metrics(f"agent:{AGENT}")) == {}


def test_window_and_enable_settings(monkeypatch: Any) -> None:
    monkeypatch.setenv("NS_WORKER_DETECT_UNUSED_ENTITLEMENT_DAYS", "45")
    monkeypatch.setenv("NS_WORKER_DETECT_OVER_PRIVILEGE", "1")
    settings = DetectionSettings()
    assert settings.unused_entitlement_days == 45
    assert settings.over_privilege is True
