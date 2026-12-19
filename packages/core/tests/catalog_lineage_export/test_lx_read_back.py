"""compare_read_back: exact match of this export's objects; other objects are ignored."""

from __future__ import annotations

from neurosphere_core.catalog.lineage_export import compare_read_back, plan_for

from .lx_support import DOMAIN_A, NOW, SCOPE_AB, build


async def _plan():  # type: ignore[no-untyped-def]
    from neurosphere_core.catalog.lineage_export import build_export

    world = await build()
    built = await build_export(world.repo, SCOPE_AB, DOMAIN_A, "unity_catalog", now=NOW)
    assert built.export is not None
    return plan_for(built.export)


def _observed(plan):  # type: ignore[no-untyped-def]
    objects = [p.name for p in plan if p.kind == "external_metadata"]
    rels = [(p.source.name, p.target.name) for p in plan if p.kind == "relationship"]
    return objects, rels


async def test_exact_match() -> None:
    plan = await _plan()
    objects, rels = _observed(plan)
    result = compare_read_back(plan, objects, rels)
    assert result.matched and not result.missing and not result.unexpected


async def test_missing_and_unexpected_fail() -> None:
    plan = await _plan()
    objects, rels = _observed(plan)
    assert not compare_read_back(plan, objects, rels[:-1]).matched
    assert not compare_read_back(plan, [], rels).matched
    extra = compare_read_back(plan, objects, [*rels, (objects[0], "main.x.y")])
    assert not extra.matched and extra.unexpected == (f"{objects[0]} -> main.x.y",)


async def test_foreign_objects_are_ignored() -> None:
    plan = await _plan()
    objects, rels = _observed(plan)
    result = compare_read_back(
        plan, [*objects, "customer_object"], [*rels, ("main.a.b", "customer_object")]
    )
    assert result.matched


def test_an_empty_plan_never_matches() -> None:
    assert not compare_read_back((), [], []).matched
