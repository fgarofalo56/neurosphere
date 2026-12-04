"""Real PRP-105 registration decisions, preserving binding mode."""

import pytest
from governance_policy.decide_helpers import (  # pyright: ignore[reportMissingImports]
    READER_V1,
    SCOPE_A,
    at,
    decider,
    publish,
    set_mode,
    world,
)
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.actions.platform_control.agent_version import (
    build_approve_diff as handler_diff,
)
from neurosphere_core.catalog.approval import RegistrationCheck, build_approve_diff


@pytest.mark.parametrize("kind", ["required_approval", "registration_required", "required_owner"])
@pytest.mark.parametrize("mode", ["audit", "enforce"])
async def test_registration_binding_result_and_mode(kind, mode):
    engine = await world()
    policy_id = await publish(engine, kind)
    if mode == "enforce":
        await set_mode(engine, policy_id, "registration", mode)
    entity = await engine.catalog.get_entity(SCOPE_A, READER_V1)
    assert isinstance(entity, AgentVersion)
    if kind == "registration_required":
        raw = entity.model_dump(mode="json")
        raw["approval"] = None
        entity = await engine.catalog.update_entity(
            SCOPE_A, AgentVersion.model_validate(raw), expected_etag=entity.etag.root
        )
        assert isinstance(entity, AgentVersion)
    result = await RegistrationCheck(decider(engine)).run(SCOPE_A, entity, now=at(1))
    assert result.mode == mode
    assert result.blocked == (mode == "enforce")
    checks = {r.check_id: r for r in result.results}
    assert checks["registration_" + kind].status == ("failed" if mode == "enforce" else "warning")
    assert '"mode":"' + mode + '"' in (checks["registration_" + kind].detail or "")
    assert build_approve_diff is handler_diff
