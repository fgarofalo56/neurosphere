"""build_export: presented reads/writes edges with an external reference, bounded and filtered."""

from __future__ import annotations

from catalog_access.access_helpers import reject  # pyright: ignore[reportMissingImports]
from neurosphere_core.catalog.lineage_export import (
    MAX_EXPORT_EDGES,
    ExportBudget,
    build_export,
    export_digest,
)

from .lx_support import DOMAIN_A, NOW, SCOPE_AB, build


async def test_asserted_edges_with_a_unity_ref_are_exported() -> None:
    world = await build()
    built = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    export = built.export
    assert export is not None
    rows = {(e.relation_type, e.external_target_ref.root, e.status.root) for e in export.edges}
    assert rows == {
        ("reads", "main.sales.orders", "asserted"),
        ("writes", "main.sales.summary", "asserted"),
    }
    assert built.skipped["inferred_excluded"] == 1
    assert built.skipped["no_external_ref"] == 1  # the blob has no three-level name
    assert export.target_system == "unity_catalog"
    assert export.export_id.startswith("lx-")
    assert built.digest == export_digest(export)
    assert built.truncated is False


async def test_inferred_only_on_request() -> None:
    world = await build()
    built = await build_export(
        world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW, include_inferred=True
    )
    assert built.export is not None
    assert "inferred" in {e.status.root for e in built.export.edges}


async def test_a_hidden_edge_is_never_exported() -> None:
    world = await build()
    await world.repo.put_override(SCOPE_AB, reject(world.edges["r-a1-orders"], "rej-1"))
    built = await build_export(
        world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW, include_inferred=True
    )
    assert built.export is not None
    hidden = [e for e in built.export.edges if e.source_id.endswith(":a1")]
    assert [e.relation_type for e in hidden] == ["writes"]
    assert built.skipped["hidden"] == 1


async def test_the_purview_rule_keeps_url_references() -> None:
    world = await build()
    built = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "purview", now=NOW)
    assert built.export is not None
    refs = {e.external_target_ref.root for e in built.export.edges}
    assert "https://store.blob.core.windows.net/c/p" in refs


async def test_nothing_qualifies_gives_no_export() -> None:
    world = await build(orders="not-a-table", summary="x")
    built = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    assert built.export is None and built.digest is None


async def test_the_entity_read_budget_truncates() -> None:
    world = await build()
    built = await build_export(
        world.repo,
        SCOPE_AB,
        DOMAIN_A,
        "unity_catalog",
        now=NOW,
        budget=ExportBudget(max_entity_reads=1),
    )
    assert built.truncated is True
    assert MAX_EXPORT_EDGES == 500
