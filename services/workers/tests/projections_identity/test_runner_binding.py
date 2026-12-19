"""The binding reaches kind ``entra_identity`` through PRP-117's entry point (AC3, AC7)."""

from __future__ import annotations

from connector_runner_role.connector_runner_support import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
)
from neurosphere_connector_entra_identity import DESCRIPTOR
from neurosphere_core.catalog.identity import EXTRA_IDENTITY_SINK, EXTRA_IDENTITY_TARGETS
from neurosphere_workers.connector_runner import discover_bindings
from neurosphere_workers.projections.identity import BINDING, IdentityProjection

from .identity_world import FAKE_TOKEN, IdentityWorld, attrs


def test_the_entry_point_resolves_to_this_binding() -> None:
    found = discover_bindings()
    assert found.found["entra_identity"] is BINDING
    assert "entra_identity" not in found.unavailable
    assert BINDING.kind == DESCRIPTOR.kind


async def test_extras_carry_one_projection_as_both_ports() -> None:
    world = IdentityWorld()
    await world.seed()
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
    assert isinstance(seen[EXTRA_IDENTITY_TARGETS], IdentityProjection)
    assert seen[EXTRA_IDENTITY_TARGETS] is seen[EXTRA_IDENTITY_SINK]


async def test_missing_credential_says_not_collected_and_leaks_nothing() -> None:
    world = IdentityWorld()
    ids = await world.seed()
    world.credential_ok = False
    await world.run()
    state = attrs(await world.identity(ids["identity"]))
    assert state["entitlement_collection"] == "not_collected"
    assert state["entitlement_reason"] == "connector_credential_unavailable"
    status = await world.statuses.get(CUSTOMER, "entra-a")
    assert status is not None and status.reason == "connector_credential_unavailable"
    assert world.tenant.requests == []
    assert FAKE_TOKEN not in status.model_dump_json()
