"""Out-of-scope edges and endpoints are never exported; nothing crosses domains or clouds."""

from __future__ import annotations

from catalog_access.access_helpers import access_edge  # pyright: ignore[reportMissingImports]
from neurosphere_core.catalog.lineage_export import build_export

from .lx_support import DOMAIN_A, DOMAIN_B, NOW, SCOPE_A, SCOPE_AB, build


async def test_a_domain_outside_the_scope_exports_nothing() -> None:
    world = await build()
    built = await build_export(world.repo, SCOPE_A, DOMAIN_B, "unity_catalog", now=NOW)
    assert built.export is None


async def test_only_the_requested_domain_is_read() -> None:
    world = await build()
    built = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    assert built.export is not None
    assert all(":b1" not in e.source_id for e in built.export.edges)
    assert built.export.domain_id.root == DOMAIN_A
    assert built.export.cloud.root == "commercial"


async def test_an_endpoint_outside_the_scope_is_skipped() -> None:
    world = await build()
    # An edge stored in domain a whose target (ledger) lives in domain b.
    edge = access_edge("r-a1-ledger", "reads", "a1", "ledger", "a", status="asserted")
    await world.repo.put_edge(SCOPE_AB, edge, None)
    narrow = await build_export(world.repo, SCOPE_A, DOMAIN_A, "unity_catalog", now=NOW)
    assert narrow.export is not None
    assert "main.fin.ledger" not in {e.external_target_ref.root for e in narrow.export.edges}
    assert narrow.skipped["out_of_scope"] == 1
    wide = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    assert wide.export is not None
    assert "main.fin.ledger" in {e.external_target_ref.root for e in wide.export.edges}
