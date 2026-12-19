"""PRP-120 AC8: when the connector, its credential or its read is missing, nothing reads as
complete and nothing a steward or an earlier run recorded is lost or lowered."""

from __future__ import annotations

from projections_labels.labels_world import (  # pyright: ignore[reportMissingImports]
    BLOB,
    SQL,
    LabelWorld,
    labels_of,
)

FIN = [("purview", "classification", "FIN.CLASS")]


async def test_no_connector_run_leaves_declared_values_and_labels_alone() -> None:
    world = LabelWorld()
    blob = await world.source(
        "blob", BLOB, sensitivity_categories=["financial"], classification="restricted"
    )
    await world.run()
    entity = await world.get(blob)
    assert labels_of(entity) == FIN
    # The connector wrote labels only: the steward's values are untouched.
    assert [str(c.root) for c in entity.sensitivity_categories.root] == ["financial"]
    assert str(entity.classification.root) == "restricted"


async def test_a_missing_credential_changes_nothing() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    sql = await world.source("sql", SQL)
    await world.run()
    world.credential_ok = False
    await world.run()
    assert labels_of(await world.get(blob)) == FIN
    assert labels_of(await world.get(sql)) == [("purview", "tag", "Gold")]


async def test_a_failed_or_truncated_read_never_clears_labels() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    await world.run()
    world.account.status = {"search": 500}
    await world.run()
    assert labels_of(await world.get(blob)) == FIN
    world.account.status = {}
    world.account.pages = 10**6
    world.account.assets = []
    await world.run()
    assert labels_of(await world.get(blob)) == FIN
