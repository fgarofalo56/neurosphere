"""Verified lineage between two matched assets becomes an inferred depends_on edge (AC6)."""

from __future__ import annotations

from .labels_world import BLOB, SQL, LabelWorld


async def test_lineage_through_a_process_becomes_one_inferred_edge() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    sql = await world.source("sql", SQL)
    await world.run()
    # Data flows blob -> process -> sql, so sql depends on blob.
    edges = await world.depends_on(sql)
    assert [(e.source_id, e.target_id) for e in edges] == [(sql, blob)]
    edge = edges[0]
    assert (
        edge.status.root == "inferred"
        if hasattr(edge.status, "root")
        else edge.status == "inferred"
    )
    assert edge.provenance.method == "import"
    assert edge.provenance.source_id.root == "purview-a"
    assert edge.evidence_ids and edge.evidence_ids[0].root.startswith("purview:lineage:")
    assert await world.depends_on(blob) == []


async def test_an_unmatched_end_creates_nothing() -> None:
    world = LabelWorld()
    sql = await world.source("sql", SQL)
    await world.run()
    assert await world.depends_on(sql) == []


async def test_lineage_off_creates_no_edge_and_no_lineage_call() -> None:
    world = LabelWorld()
    await world.source("blob", BLOB)
    sql = await world.source("sql", SQL)
    await world.run(world.config(settings={"account_name": "acct-synthetic"}))
    assert await world.depends_on(sql) == []
    assert not any("/lineage/" in r.url.path for r in world.account.requests)


async def test_a_second_run_does_not_duplicate_the_edge() -> None:
    world = LabelWorld()
    await world.source("blob", BLOB)
    sql = await world.source("sql", SQL)
    await world.run()
    await world.run()
    assert len(await world.depends_on(sql)) == 1


async def test_a_truncated_run_does_not_touch_edges() -> None:
    world = LabelWorld()
    await world.source("blob", BLOB)
    sql = await world.source("sql", SQL)
    await world.run()
    world.account.pages = 10**6
    world.account.lineage = []
    await world.run()
    edges = await world.depends_on(sql)
    assert len(edges) == 1
    assert edges[0].validity.valid_to is None
