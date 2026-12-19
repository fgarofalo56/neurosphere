"""Removing labels needs a complete read; a truncated or failed read removes nothing (AC2, AC6)."""

from __future__ import annotations

from .labels_world import BLOB, SQL, LabelWorld, labels_of


async def test_a_complete_run_removes_a_label_the_source_no_longer_has() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    await world.run()
    assert labels_of(await world.get(blob))
    world.account.assets[0]["classification"] = []
    await world.run()
    assert labels_of(await world.get(blob)) == []


async def test_an_asset_gone_from_a_complete_listing_loses_its_labels() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    sql = await world.source("sql", SQL)
    await world.run()
    world.account.assets = [a for a in world.account.assets if a["id"] != "g-blob"]
    await world.run()
    assert labels_of(await world.get(blob)) == []
    assert labels_of(await world.get(sql)) == [("purview", "tag", "Gold")]


async def test_a_truncated_run_removes_nothing() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    sql = await world.source("sql", SQL)
    await world.run()
    # The listing now never ends (page cap) and no longer shows the blob asset.
    world.account.pages = 10**6
    world.account.assets = [a for a in world.account.assets if a["id"] != "g-blob"]
    await world.run()
    assert labels_of(await world.get(blob)) == [("purview", "classification", "FIN.CLASS")]
    assert labels_of(await world.get(sql)) == [("purview", "tag", "Gold")]


async def test_a_failing_or_empty_read_removes_nothing() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    await world.run()
    world.account.status = {"search": 403}
    await world.run()
    assert labels_of(await world.get(blob)) == [("purview", "classification", "FIN.CLASS")]
    world.account.status = {}
    world.account.assets = []  # a role that sees nothing looks like an empty account
    await world.run()
    assert labels_of(await world.get(blob)) == [("purview", "classification", "FIN.CLASS")]
