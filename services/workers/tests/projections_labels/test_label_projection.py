"""Matched assets get labels, nothing else changes, unmatched assets create nothing (AC2)."""

from __future__ import annotations

from neurosphere_core.catalog.protocol import EntityFilter
from neurosphere_core.paging import PageRequest

from .labels_world import BLOB, SQL, LabelWorld, labels_of


async def test_labels_are_written_to_matched_sources_only() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB + "/", classification="internal")
    sql = await world.source("sql", SQL)
    await world.source("nothing", None)
    await world.run()

    entity = await world.get(blob)
    assert labels_of(entity) == [("purview", "classification", "FIN.CLASS")]
    label = entity.external_labels[0]
    assert label.source_asset_ref.root == BLOB
    assert str(label.observed_at.root).startswith("2026-12-1")
    # Nothing else moved: classification and sensitivity are the steward's, never the connector's.
    assert str(entity.classification.root) == "internal"
    assert entity.sensitivity_categories.root == []
    assert labels_of(await world.get(sql)) == [("purview", "tag", "Gold")]
    # An unmatched asset creates no entity.
    entities = await world.catalog.list_entities(
        await world.scopes.get(),
        EntityFilter(entity_types=["grounding_source"]),
        PageRequest(page_size=50),
    )
    assert len(entities.items) == 3
    status = await world.statuses.get("acme", "purview-a")
    assert status is not None and status.coverage_expected == 2 and status.coverage_answered == 2


async def test_an_unchanged_label_set_writes_nothing() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    await world.run()
    first = await world.get(blob)
    await world.run()
    second = await world.get(blob)
    assert second.etag == first.etag
    assert second.external_labels[0].observed_at == first.external_labels[0].observed_at


async def test_other_systems_labels_are_kept() -> None:
    world = LabelWorld()
    blob = await world.source(
        "blob",
        BLOB,
        external_labels=[
            {
                "system": "unity_catalog",
                "label_kind": "tag",
                "label_id": "pii",
                "label_name": "pii",
                "source_asset_ref": None,
                "observed_at": "2026-12-01T08:00:00Z",
            }
        ],
    )
    await world.run()
    assert labels_of(await world.get(blob)) == [
        ("purview", "classification", "FIN.CLASS"),
        ("unity_catalog", "tag", "pii"),
    ]


async def test_etag_conflicts_are_bounded_and_counted() -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from neurosphere_core.catalog.labels import AssetObservation, LabelRun, LabelValue
    from neurosphere_core.errors import StaleVersionError
    from neurosphere_workers.projections.labels import LabelProjection

    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    entity = await world.get(blob)
    calls = {"n": 0}

    class Fields:
        async def update_fields(self, **_: object) -> bool:
            calls["n"] += 1
            raise StaleVersionError(reason="stale_version")

    class Catalog:
        async def list_entities(self, **_: object) -> list[object]:
            return [entity]

        async def get_entity(self, _id: str) -> object:
            return entity

    env = SimpleNamespace(
        catalog=Catalog(), sinks=SimpleNamespace(update_fields=Fields(), upsert_edges=None)
    )
    projection = LabelProjection(env, "purview")  # type: ignore[arg-type]
    run = LabelRun(
        system="purview",
        observed_at=datetime(2026, 12, 18, tzinfo=UTC),
        assets=(
            AssetObservation(
                asset_ref=BLOB,
                labels=(LabelValue(label_kind="tag", label_id="x", label_name="x"),),
            ),
        ),
    )
    await projection.record(run)
    assert calls["n"] == 3
    assert projection.counters["label_write_conflict"] == 1
