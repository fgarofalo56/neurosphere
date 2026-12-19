"""The access engine reads effective sensitivity: PII by customer label only, with its source."""

from __future__ import annotations

from catalog_access.access_helpers import (  # pyright: ignore[reportMissingImports]
    SCOPE_AB,
    access_edge,
    build_world,
    make_engine,
)
from neurosphere_contracts.catalog.v1.label_mapping import LabelMapping
from neurosphere_core.catalog.graph.access import AccessQuery
from neurosphere_core.catalog.labels import LabelResolver, SystemConnection
from neurosphere_core.scope import IdentityScope

from .labels_support import connection, labelled, mapping

MAP = mapping([("classification", "finance-pii", ["pii"], "confidential")])


class _Maps:
    def __init__(self, *maps: LabelMapping) -> None:
        self._maps = maps

    async def mappings(self, scope: IdentityScope) -> list[LabelMapping]:
        return list(self._maps)


class _Conns:
    def __init__(self, *conns: SystemConnection) -> None:
        self._conns = conns

    async def connections(self, scope: IdentityScope) -> list[SystemConnection]:
        return list(self._conns)


async def _world():  # type: ignore[no-untyped-def]
    world = await build_world()
    labelled_asset = labelled("labelled", [("purview", "classification", "finance-pii")])
    await world.repo.create_entity(SCOPE_AB, labelled_asset)
    edge = access_edge("lbl", "reads", "a1", "labelled", "a")
    await world.repo.put_edge(SCOPE_AB, edge, None)
    return world


async def test_pii_only_by_customer_label_is_found_with_source() -> None:
    world = await _world()
    engine = make_engine(world.repo, labels=LabelResolver(_Maps(MAP), _Conns(connection())))
    result = await engine.who_accesses(SCOPE_AB, AccessQuery(sensitivity_categories=["pii"]))
    rows = [r for r in result.rows if r.asset_id.endswith(":labelled")]
    assert rows and all(r.sensitivity_source == "customer_label" for r in rows)
    declared = [r for r in result.rows if r.asset_id.endswith(":customers")]
    assert declared and all(r.sensitivity_source == "curated" for r in declared)
    purview = next(s for s in result.label_coverage.systems if s.system == "purview")  # type: ignore[union-attr]
    assert purview.state == "connected"
    assert purview.assets_matched == 1


async def test_without_labels_the_answer_is_neurosphere_only_and_not_connected() -> None:
    world = await _world()
    engine = make_engine(world.repo)
    result = await engine.who_accesses(SCOPE_AB, AccessQuery(sensitivity_categories=["pii"]))
    assert not any(r.asset_id.endswith(":labelled") for r in result.rows)
    assert result.label_coverage is not None
    assert result.label_coverage.state == "not_connected"


async def test_unreadable_mappings_never_lower_declared_values() -> None:
    class Broken:
        async def mappings(self, scope: IdentityScope) -> list[LabelMapping]:
            raise RuntimeError("down")

    world = await _world()
    engine = make_engine(world.repo, labels=LabelResolver(Broken(), _Conns(connection())))
    result = await engine.who_accesses(SCOPE_AB, AccessQuery(sensitivity_categories=["pii"]))
    assert any(r.asset_id.endswith(":customers") for r in result.rows)
    assert all(s.state != "connected" for s in result.label_coverage.systems)  # type: ignore[union-attr]
