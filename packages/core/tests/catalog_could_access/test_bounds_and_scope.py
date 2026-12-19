"""Truncation, request ceilings, inherited scope and scope leaks (PRP-119 criteria 1 and 3)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from neurosphere_core.catalog.graph.entitlement_access import (
    MAX_COULD_ASSETS,
    MAX_COULD_ROWS,
    CouldAccessEngine,
    CouldBudget,
    CouldQuery,
    CouldQueryError,
)
from neurosphere_core.catalog.repo import InMemoryCatalogRepository

from .could_support import (
    CLIENT_B,
    D1,
    D2,
    agent_version,
    edge,
    grounding,
    identity,
    make_scope,
)

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
COLLECTED: dict[str, Any] = {
    "entitlement_collection": "collected",
    "entitlement_collected_at": "2026-12-18T08:00:00Z",
    "entitlement_planes": "azure_rbac",
}
FULL = make_scope([D1, D2])


def engine(repo: InMemoryCatalogRepository) -> CouldAccessEngine:
    return CouldAccessEngine(repo, now=lambda: NOW)


async def two_domain_world() -> InMemoryCatalogRepository:
    """D1 holds a PII asset and bot-a; D2 holds a PII asset and bot-b with its own identity."""
    repo = InMemoryCatalogRepository()
    for name, domain, client in (("a", D1, None), ("b", D2, CLIENT_B)):
        av = agent_version(f"bot-{name}", domain)
        ident = identity(
            **({"client_id": client} if client else {}), domain=domain, attributes=COLLECTED
        )
        asset = grounding(f"pii-{name}", domain, sensitivity_categories=["pii"])
        for entity in (av, ident, asset):
            await repo.create_entity(FULL, entity)
        await repo.put_edge(FULL, edge("runs_as", av.id, ident.id, domain), None)
        await repo.put_edge(FULL, edge("entitled_to", ident.id, asset.id, domain), None)
    return repo


async def test_out_of_scope_subjects_assets_and_identities_never_appear() -> None:
    repo = await two_domain_world()
    seen = await engine(repo).who_could(
        make_scope([D1]), CouldQuery(sensitivity_categories=["pii"])
    )
    dump = seen.model_dump_json()
    assert "pii-a" in dump
    assert "pii-b" not in dump
    assert "bot-b" not in dump
    assert CLIENT_B not in dump
    assert seen.coverage.identities_by_state["collected"] == 1  # the D2 identity is not counted
    assert seen.assets_scanned == 1


async def test_requested_out_of_scope_asset_reads_as_missing() -> None:
    repo = await two_domain_world()
    other = grounding("pii-b", D2).id
    result = await engine(repo).who_could(make_scope([D1]), CouldQuery(asset_ids=[other]))
    assert result.rows == [] and result.assets == [] and result.assets_scanned == 0


async def test_cross_domain_subject_in_scope_of_neither_is_hidden() -> None:
    """A D1 asset entitled to an identity that only D2 subjects run as: the subject is hidden."""
    repo = await two_domain_world()
    asset_a = grounding("pii-a", D1).id
    bot_b = agent_version("bot-b", D2)
    ident_b = identity(client_id=CLIENT_B, domain=D2, attributes=COLLECTED)
    extra = edge(
        "entitled_to", ident_b.id, asset_a, D1, id="commercial:acme:entra:entitled_to:bb01"
    )
    await repo.put_edge(FULL, extra, None)
    result = await engine(repo).who_could(make_scope([D1]), CouldQuery(asset_ids=[asset_a]))
    assert bot_b.id not in result.model_dump_json()
    assert all(r.identity_id != ident_b.id for r in result.rows)


async def test_inherited_scope_ref_is_shown() -> None:
    repo = await two_domain_world()
    result = await engine(repo).who_could(
        make_scope([D1]), CouldQuery(sensitivity_categories=["pii"])
    )
    refs = {r.scope_ref for r in result.rows}
    assert any(ref and "/resourceGroups/" in ref for ref in refs)  # subscription or group wide


async def test_asset_ceiling_truncates_and_says_so() -> None:
    repo = await two_domain_world()
    result = await engine(repo).who_could(
        FULL, CouldQuery(sensitivity_categories=["pii"], budget=CouldBudget(max_assets=1))
    )
    assert result.truncated
    assert result.truncated_reason == "max_assets"
    assert result.bound.max_assets == 1


async def test_row_ceiling_truncates() -> None:
    repo = await two_domain_world()
    result = await engine(repo).who_could(
        FULL, CouldQuery(sensitivity_categories=["pii"], budget=CouldBudget(max_rows=1))
    )
    assert len(result.rows) == 1
    assert result.truncated_reason == "max_rows"


async def test_request_values_can_only_lower_ceilings() -> None:
    repo = await two_domain_world()
    huge = CouldBudget(max_assets=10**9, max_rows=10**9, timeout_ms=10**9)
    result = await engine(repo).who_could(FULL, CouldQuery(budget=huge))
    assert result.bound.max_assets == MAX_COULD_ASSETS
    assert result.bound.max_rows == MAX_COULD_ROWS
    assert result.bound.timeout_ms == 10_000


async def test_timeout_truncates() -> None:
    repo = await two_domain_world()
    ticks = iter(range(0, 10_000))
    slow = CouldAccessEngine(repo, clock=lambda: float(next(ticks)) * 100.0, now=lambda: NOW)
    result = await slow.who_could(FULL, CouldQuery(sensitivity_categories=["pii"]))
    assert result.truncated
    assert result.truncated_reason == "timeout_ms"


async def test_too_many_asset_ids_is_refused() -> None:
    repo = await two_domain_world()
    with pytest.raises(CouldQueryError) as err:
        await engine(repo).who_could(FULL, CouldQuery(asset_ids=[f"x{i}" for i in range(51)]))
    assert err.value.reason == "too_many_assets"
