"""The binding reaches kinds purview and unity_catalog through PRP-117's entry point."""

from __future__ import annotations

from connector_runner_role.connector_runner_support import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
)
from neurosphere_connector_purview import DESCRIPTOR
from neurosphere_core.catalog.labels import EXTRA_LABEL_SINK, EXTRA_LABEL_TARGETS
from neurosphere_workers.connector_runner import discover_bindings
from neurosphere_workers.projections.labels import BINDING, UNITY_BINDING, LabelProjection

from .labels_world import BLOB, FAKE_TOKEN, LabelWorld


def test_the_entry_points_resolve_to_these_bindings() -> None:
    found = discover_bindings()
    assert found.found["purview"] is BINDING
    assert found.found["unity_catalog"] is UNITY_BINDING
    assert BINDING.kind == DESCRIPTOR.kind == "purview"
    assert UNITY_BINDING.kind == "unity_catalog"
    assert not {"purview", "unity_catalog"} & set(found.unavailable)


async def test_extras_carry_one_projection_as_both_ports() -> None:
    world = LabelWorld()
    await world.source("blob", BLOB)
    seen: dict[str, object] = {}
    real = BINDING.extras
    assert real is not None

    def spy(env):  # type: ignore[no-untyped-def]
        out = real(env)
        seen.update(out)  # type: ignore[arg-type]
        return out

    object.__setattr__(BINDING, "extras", spy)
    try:
        await world.run()
    finally:
        object.__setattr__(BINDING, "extras", real)
    assert isinstance(seen[EXTRA_LABEL_TARGETS], LabelProjection)
    assert seen[EXTRA_LABEL_TARGETS] is seen[EXTRA_LABEL_SINK]


async def test_missing_credential_says_so_and_leaks_nothing() -> None:
    world = LabelWorld()
    blob = await world.source("blob", BLOB)
    world.credential_ok = False
    await world.run()
    status = await world.statuses.get(CUSTOMER, "purview-a")
    assert status is not None and status.reason == "connector_credential_unavailable"
    assert FAKE_TOKEN not in status.model_dump_json()
    assert world.account.requests == []
    assert (await world.get(blob)).external_labels == []


async def test_a_unity_run_is_not_applied_through_the_purview_binding() -> None:
    from datetime import UTC, datetime

    from neurosphere_core.catalog.labels import LabelRun

    world = LabelWorld()
    blob = await world.source("blob", BLOB)

    class Env:  # a minimal environment: the projection returns before touching it
        sinks = None

    projection = LabelProjection(Env(), "purview")  # type: ignore[arg-type]
    await projection.record(
        LabelRun(system="unity_catalog", observed_at=datetime.now(UTC), labels_complete=True)
    )
    assert (await world.get(blob)).external_labels == []
