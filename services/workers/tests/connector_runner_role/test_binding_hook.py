# ruff: noqa: E501 - fake package sources are inline strings
"""Discovery of descriptors and bindings by entry point, and the binding hook (PRP-117 cl. 13).

The test bindings are registered from a tmp path (a fake installed distribution): nothing under
``connector_runner/`` is edited to make a kind receive its targets, sinks and extras.
"""

from __future__ import annotations

import importlib
import sys
import textwrap
from pathlib import Path

import pytest
from neurosphere_connector import RunContext, RunResult
from neurosphere_workers.connector_runner import discover_bindings, discover_descriptors

from .connector_runner_support import (
    CUSTOMER,
    World,
    grounding_doc,
    label,
    make_config,
    make_descriptor,
    run_once,
)

BINDING_SRC = """
from neurosphere_connector import ConnectorBinding, InventoryPorts

async def _targets(env):
    return [f"{env.customer_id}/{env.config_id}/t1"]

def _inventory(env):
    return InventoryPorts(
        create=env.sinks.create,
        update_fields=env.sinks.update_fields,
        upsert_edges=env.sinks.upsert_edges,
    )

def _extras(env):
    return {"projection": "demo-projection"}

BINDING = ConnectorBinding(kind="m365_copilot", targets=_targets, inventory=_inventory, extras=_extras)
WRONG_KIND = ConnectorBinding(kind="m365_copilot")
BROKEN = ConnectorBinding(kind="m365_copilot", targets=lambda env: 1 / 0)
RESERVED = ConnectorBinding(kind="m365_copilot", extras=lambda env: {"targets": ["x"]})
"""


def _install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module: str, entries: str) -> None:
    """A fake installed distribution: module source plus ``entry_points.txt`` in a dist-info."""
    (tmp_path / f"{module}.py").write_text(textwrap.dedent(BINDING_SRC), encoding="utf-8")
    info = tmp_path / f"{module}-0.0.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {module}\nVersion: 0.0.0\n", "utf-8"
    )
    (info / "entry_points.txt").write_text(entries, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    monkeypatch.delitem(sys.modules, module, raising=False)


def test_missing_binding_modules_are_recorded_and_do_not_crash() -> None:
    found = discover_bindings()
    # PRP-120 has not written these modules yet (PRP-118 wrote entra_identity).
    assert "entra_identity" in found.found
    for kind in ("purview", "unity_catalog"):
        assert found.unavailable[kind] == "binding_unavailable"
        assert kind not in found.found


def test_the_ten_scaffolds_are_discovered_with_matching_kinds() -> None:
    found = discover_descriptors()
    assert {"entra_identity", "purview", "m365_copilot", "github_issues"} <= set(found.found)
    assert all(descriptor.kind == name for name, descriptor in found.found.items())


async def test_a_registered_binding_reaches_its_kind_with_no_runner_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path,
        monkeypatch,
        "demo_binding_pkg",
        "[neurosphere.connector_bindings]\nm365_copilot = demo_binding_pkg:BINDING\n",
    )
    bindings = discover_bindings()
    assert "m365_copilot" in bindings.found

    seen: dict[str, object] = {}

    async def collect(ctx: RunContext) -> RunResult:
        seen["extras"] = dict(ctx.extras)
        update = ctx.extras["update_fields"]
        seen["updated"] = await update.update_fields(  # type: ignore[attr-defined]
            entity_id=grounding_doc()["id"], fields={"external_labels": [label("renamed")]}
        )
        seen["created"] = await ctx.inventory.create(
            entity_kind="agent",
            natural_key="new-bot",
            attributes={
                "display_name": "New",
                "agent_kind": "assistant",
                "platform": "other",
                "source_id": "m365",
            },
        )
        return RunResult()

    world = World()
    from neurosphere_core.catalog.repo.documents import parse_entity

    await world.catalog.create_entity(await world.scopes.get(), parse_entity(grounding_doc()))
    runner = world.runner(
        [make_descriptor(collect=collect)], [make_config(settings={})], bindings=bindings
    )
    await run_once(runner)
    extras = seen["extras"]
    assert isinstance(extras, dict)
    assert extras["targets"] == (f"{CUSTOMER}/cfg-a/t1",)
    assert extras["projection"] == "demo-projection"
    assert {"update_fields", "upsert_edges"} <= set(extras)
    status = await world.statuses.get(CUSTOMER, "cfg-a")
    assert status is not None
    assert status.reason is None, status.reason
    assert seen["updated"] is True
    assert seen["created"] is True
    stored = await world.catalog.get_entity(await world.scopes.get(), grounding_doc()["id"])
    assert stored is not None
    assert [x.label_id for x in stored.external_labels] == ["renamed"]  # type: ignore[union-attr]


async def test_a_kind_without_a_binding_gets_the_create_only_sink_and_nothing_else() -> None:
    seen: dict[str, object] = {}

    async def collect(ctx: RunContext) -> RunResult:
        seen["extras"] = dict(ctx.extras)
        return RunResult()

    world = World()
    runner = world.runner([make_descriptor(collect=collect)], [make_config()])
    await run_once(runner)
    assert seen["extras"] == {}


def test_a_binding_whose_entry_name_differs_from_its_kind_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path,
        monkeypatch,
        "demo_mismatch_pkg",
        "[neurosphere.connector_bindings]\ncursor = demo_mismatch_pkg:WRONG_KIND\n",
    )
    found = discover_bindings()
    assert "cursor" not in found.found
    assert found.unavailable["cursor"] == "binding_kind_mismatch"


def test_duplicate_binding_names_are_refused_for_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path,
        monkeypatch,
        "demo_dup_one",
        "[neurosphere.connector_bindings]\nm365_copilot = demo_dup_one:BINDING\n",
    )
    other = tmp_path / "other"
    other.mkdir()
    _install(
        other,
        monkeypatch,
        "demo_dup_two",
        "[neurosphere.connector_bindings]\nm365_copilot = demo_dup_two:BINDING\n",
    )
    found = discover_bindings()
    assert "m365_copilot" not in found.found
    assert found.unavailable["m365_copilot"] == "binding_duplicate_kind"


@pytest.mark.parametrize("attr", ["BROKEN", "RESERVED"])
async def test_a_failing_binding_falls_back_to_the_default_sink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attr: str
) -> None:
    _install(
        tmp_path,
        monkeypatch,
        f"demo_{attr.lower()}_pkg",
        f"[neurosphere.connector_bindings]\nm365_copilot = demo_{attr.lower()}_pkg:{attr}\n",
    )
    seen: dict[str, object] = {}

    async def collect(ctx: RunContext) -> RunResult:
        seen["extras"] = dict(ctx.extras)
        return RunResult()

    world = World()
    runner = world.runner(
        [make_descriptor(collect=collect)], [make_config()], bindings=discover_bindings()
    )
    await run_once(runner)
    assert seen["extras"] == {}
    status = await world.statuses.get(CUSTOMER, "cfg-a")
    assert status is not None
    assert (status.state, status.reason) == ("degraded", "binding_unavailable")


def test_one_broken_descriptor_package_does_not_stop_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = """
from neurosphere_connector import not_built_descriptor
GOOD = not_built_descriptor(kind="demo_good", display_name="G", package_dir="demo-good", owner_prp="PRP-1")
MISNAMED = not_built_descriptor(kind="demo_other", display_name="M", package_dir="demo-m", owner_prp="PRP-1")
NOT_A_DESCRIPTOR = 42
"""
    (tmp_path / "demo_desc_pkg.py").write_text(textwrap.dedent(src), encoding="utf-8")
    info = tmp_path / "demo_desc_pkg-0.0.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: demo_desc_pkg\nVersion: 0.0.0\n", "utf-8"
    )
    (info / "entry_points.txt").write_text(
        "[neurosphere.connectors]\n"
        "demo_good = demo_desc_pkg:GOOD\n"
        "demo_misnamed = demo_desc_pkg:MISNAMED\n"
        "demo_invalid = demo_desc_pkg:NOT_A_DESCRIPTOR\n"
        "demo_missing = no_such_module_anywhere:DESCRIPTOR\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    found = discover_descriptors()
    assert "demo_good" in found.found
    assert found.refused == {
        "demo_misnamed": "descriptor_kind_mismatch",
        "demo_invalid": "descriptor_invalid",
        "demo_missing": "descriptor_import_failed",
    }
    assert "entra_identity" in found.found  # the installed scaffolds are unaffected
