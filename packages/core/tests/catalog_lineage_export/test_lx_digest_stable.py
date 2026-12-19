"""The digest and export id are stable for one edge set and change with it; the diff binds both."""

from __future__ import annotations

from datetime import timedelta

import pytest
from catalog_access.access_helpers import reject  # pyright: ignore[reportMissingImports]
from neurosphere_core.catalog.lineage_export import (
    DIFF_INVALID,
    build_export,
    export_diff,
    parse_export_diff,
)
from neurosphere_core.errors import InvalidSchemaError

from .lx_support import DOMAIN_A, NOW, SCOPE_AB, build


async def test_rebuild_later_gives_the_same_id_and_digest() -> None:
    world = await build()
    one = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    two = await build_export(
        world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW + timedelta(hours=1)
    )
    assert one.export is not None and two.export is not None
    assert one.digest == two.digest
    assert one.export.export_id == two.export.export_id
    assert one.export.generated_at != two.export.generated_at


async def test_a_changed_edge_set_changes_the_digest() -> None:
    world = await build()
    before = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    await world.repo.put_override(SCOPE_AB, reject(world.edges["w-a1-summary"], "rej-2"))
    after = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    assert before.digest != after.digest
    assert before.export is not None and after.export is not None
    assert before.export.export_id != after.export.export_id


async def test_diff_round_trips_and_names_the_plan() -> None:
    world = await build()
    built = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    assert built.export is not None
    parsed = parse_export_diff(export_diff(built.export))
    assert parsed.digest == built.digest
    kinds = [p.kind for p in parsed.plan]
    assert kinds == ["external_metadata", "relationship", "relationship"]
    assert all(p.name.startswith("ns_") for p in parsed.plan if p.kind == "external_metadata")


async def test_a_tampered_export_or_plan_is_refused() -> None:
    world = await build()
    built = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    assert built.export is not None
    raw = export_diff(built.export).model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["operations"][1]["value"]["edges"][0]["external_target_ref"] = "main.other.table"
    with pytest.raises(InvalidSchemaError) as info:
        parse_export_diff(raw)
    assert info.value.reason == DIFF_INVALID
    raw = export_diff(built.export).model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["operations"][2]["value"] = []
    with pytest.raises(InvalidSchemaError):
        parse_export_diff(raw)
    raw = export_diff(built.export).model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["operations"] = raw["operations"][:2]
    with pytest.raises(InvalidSchemaError):
        parse_export_diff(raw)
