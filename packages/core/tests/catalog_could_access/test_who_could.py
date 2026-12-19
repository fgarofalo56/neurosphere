"""Who could: rows, access floor, did flag, hidden edges, coverage (PRP-119 criteria 1-2)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neurosphere_contracts.catalog.v1.edge_override import EdgeOverride
from neurosphere_core.catalog.graph.entitlement_access import (
    DATA_PLANE_STATEMENT,
    CouldAccessEngine,
    CouldQuery,
)
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge
from neurosphere_core.scope import IdentityScope

from .could_support import (
    CLIENT_B,
    D1,
    D2,
    NS,
    agent,
    agent_version,
    edge,
    grounding,
    identity,
    make_scope,
    usage_edge,
)

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
COLLECTED: dict[str, Any] = {
    "entitlement_collection": "collected",
    "entitlement_collected_at": "2026-12-18T08:00:00Z",
    "entitlement_planes": "azure_rbac,directory",
}


def engine(repo: InMemoryCatalogRepository) -> CouldAccessEngine:
    return CouldAccessEngine(repo, now=lambda: NOW)


async def world(
    *, attrs: dict[str, Any] | None = None
) -> tuple[InMemoryCatalogRepository, dict[str, str]]:
    """Domain D1: agent bot (version v1) runs as identity A, which holds read+admin on a PII
    asset; an unrelated agent has no identity."""
    repo = InMemoryCatalogRepository()
    full = make_scope([D1, D2])
    av = agent_version("bot")
    ident = identity(attributes=COLLECTED if attrs is None else attrs)
    pii = grounding("pii", D1, sensitivity_categories=["pii"])
    plain = grounding("plain", D1, sensitivity_categories=["financial"])
    for entity in (agent("bot"), agent("loner"), av, ident, pii, plain):
        await repo.create_entity(full, entity)
    runs = await repo.put_edge(full, edge("runs_as", av.id, ident.id), None)
    ent = await repo.put_edge(full, edge("entitled_to", ident.id, pii.id), None)
    await repo.put_edge(full, edge("entitled_to", ident.id, plain.id), None)
    return repo, {
        "av": av.id,
        "ident": ident.id,
        "pii": pii.id,
        "plain": plain.id,
        "runs": runs.id,
        "ent": ent.id,
    }


async def test_pii_write_rows_carry_identity_entitlement_and_asset() -> None:
    repo, ids = await world()
    query = CouldQuery(sensitivity_categories=["pii"], min_access="write")
    result = await engine(repo).who_could(make_scope([D1, D2]), query)
    assert [r.access for r in result.rows] == ["admin"]
    row = result.rows[0]
    assert row.subject_id == ids["av"]
    assert row.identity_id == ids["ident"]
    assert row.asset_id == ids["pii"]
    assert row.role_or_permission == "Mail.ReadWrite"
    assert row.plane == "data"
    assert row.source == "entra_graph"
    assert row.sensitivity_source == "curated"
    assert row.did is False
    assert row.evidence_ids == [ids["ent"], ids["runs"], ids["ident"]]
    assert [a.id for a in result.assets] == [ids["pii"]]
    assert not result.truncated


async def test_read_floor_returns_both_entitlements() -> None:
    repo, _ = await world()
    result = await engine(repo).who_could(
        make_scope([D1, D2]), CouldQuery(sensitivity_categories=["pii"])
    )
    assert sorted(r.access for r in result.rows) == ["admin", "read"]


async def test_did_flag_comes_from_observed_edges_in_the_window() -> None:
    repo, ids = await world()
    full = make_scope([D1, D2])
    recent = usage_edge("reads", "bot", ids["pii"], "2026-12-10T00:00:00Z")
    await repo.put_edge(full, recent, None)
    result = await engine(repo).who_could(full, CouldQuery(sensitivity_categories=["pii"]))
    assert {r.did for r in result.rows} == {True}
    assert result.rows[0].did_modes == ["read"]
    narrow = await engine(repo).who_could(
        full, CouldQuery(sensitivity_categories=["pii"], did_window_days=3)
    )
    assert {r.did for r in narrow.rows} == {False}


async def test_rejected_usage_edge_is_not_use() -> None:
    repo, ids = await world()
    full = make_scope([D1, D2])
    used = await repo.put_edge(
        full, usage_edge("reads", "bot", ids["pii"], "2026-12-10T00:00:00Z"), None
    )
    raw: dict[str, Any] = {
        "schema_version": "1.0.0",
        "id": f"commercial:{NS}:neurosphere:edge_override:rej1",
        "edge_id": used.id,
        "relation_type": "reads",
        "expected_edge_version": int(used.version.root),
        "expected_edge_etag": used.etag.root,
        "cloud": "commercial",
        "customer_id": NS,
        "domain_id": D1,
        "decision": "reject",
        "decided_at": "2026-12-11T09:00:00Z",
        "actor": f"commercial:{NS}:entra:person:psn_0123456789abcdef",
        "reason": "wrong",
        "set_confidence": None,
        "lock": None,
    }
    await repo.put_override(full, EdgeOverride.model_validate(raw))
    result = await engine(repo).who_could(full, CouldQuery(sensitivity_categories=["pii"]))
    assert {r.did for r in result.rows} == {False}


async def test_coverage_counts_states_and_planes_and_is_never_complete() -> None:
    repo, _ = await world()
    full = make_scope([D1, D2])
    never = identity(client_id=CLIENT_B)
    await repo.create_entity(full, never)
    result = await engine(repo).who_could(full, CouldQuery(sensitivity_categories=["pii"]))
    cov = result.coverage
    assert cov.state == "partial"
    assert cov.identities_by_state["collected"] == 1
    assert cov.identities_by_state["declared_only"] == 1  # identity() declares by default
    assert cov.planes_collected == ["azure_rbac", "directory"]
    assert cov.newest_collected_at == "2026-12-18T08:00:00Z"
    assert cov.subjects_without_identity == 1  # the loner agent; bot has a version identity
    assert cov.data_plane_statement == DATA_PLANE_STATEMENT
    assert result.label_coverage is not None


async def test_nothing_collected_gives_coverage_and_no_rows() -> None:
    repo, _ = await world(attrs={})
    result = await engine(repo).who_could(
        make_scope([D1, D2]), CouldQuery(sensitivity_categories=["pii"])
    )
    assert result.rows == []
    assert result.coverage.state == "not_collected"
    assert result.coverage.identities_by_state["declared_only"] == 1


async def test_failed_identity_contributes_no_rows() -> None:
    repo, _ = await world(attrs={"entitlement_collection": "failed"})
    result = await engine(repo).who_could(
        make_scope([D1, D2]), CouldQuery(sensitivity_categories=["pii"])
    )
    assert result.rows == []
    assert result.coverage.identities_by_state["failed"] == 1
    assert result.coverage.state == "not_collected"


async def test_unassessed_asset_is_listed_only_when_asked_and_never_matched() -> None:
    repo, _ = await world()
    full = make_scope([D1, D2])
    mystery = grounding(
        "mystery", D1, sensitivity_categories=None, classification="unknown", external_labels=None
    )
    await repo.create_entity(full, mystery)
    asked = await engine(repo).who_could(
        full, CouldQuery(sensitivity_categories=["pii"], include_unassessed=True)
    )
    assert asked.unassessed_count is not None and asked.unassessed_count >= 1
    assert mystery.id not in {a.id for a in asked.assets}
    plain = await engine(repo).who_could(full, CouldQuery(sensitivity_categories=["pii"]))
    assert plain.unassessed_assets is None


def test_edge_helper_is_parseable() -> None:
    assert parse_edge is not None
    assert isinstance(make_scope([D1]), IdentityScope)
