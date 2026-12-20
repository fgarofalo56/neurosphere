"""PRP-127 criterion 1: drafting, registering and retiring an AI system; member visibility."""

from __future__ import annotations

import pytest
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.risk import MEMBER_NOT_VISIBLE

from .risk_world import (
    ADMIN,
    AGENT_A,
    AGENT_B,
    AGENT_HIDDEN,
    DEPLOY_A,
    DOMAIN_A,
    GOV_AGENT,
    OTHER_CUSTOMER_AGENT,
    OUTSIDER,
    STEWARD,
    TOOL_A,
    VERSION_A,
    VIEWER,
    build_world,
    drafted,
    principal_id,
    system_input,
)


async def test_a_steward_drafts_a_system_of_visible_members() -> None:
    world = build_world()
    stored = await world.service.create_system(
        STEWARD, DOMAIN_A, system_input(members=(AGENT_A, VERSION_A, DEPLOY_A)), correlation_id="c1"
    )
    assert stored.system.state == "draft"
    assert stored.system.version == 1
    assert stored.system.current_determination_id is None
    # Members were read with THE CALLER's scope, never a system caller.
    assert {who for who, _ in world.lookups} == {principal_id("b")}
    operations = [r["operation"] for r in world.audit_records()]
    assert operations.count("risk.system_register") == 2  # before + after


@pytest.mark.parametrize(
    "member",
    [
        AGENT_HIDDEN,  # outside the caller's scope
        AGENT_B,  # visible to the caller, but in another domain
        GOV_AGENT,  # another cloud
        OTHER_CUSTOMER_AGENT,  # another customer
        TOOL_A,  # not an agent, agent version or model deployment
        "commercial:acme:foundry:agent:does-not-exist",  # missing
    ],
)
async def test_a_member_that_is_not_visible_in_the_domain_is_one_refusal(member: str) -> None:
    world = build_world()
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.create_system(
            STEWARD, DOMAIN_A, system_input(members=(AGENT_A, member)), correlation_id="c1"
        )
    assert caught.value.reason == MEMBER_NOT_VISIBLE
    # The same body for every cause: a missing id and a hidden one are indistinguishable.
    assert str(caught.value) == "a member id is not visible in this domain"
    assert [(i.pointer, i.detail) for i in caught.value.errors or ()] == [
        ("/member_ids", "a member id is not visible in this domain")
    ]
    assert member not in world.audit_text()
    assert await world.stores.systems.get("acme", DOMAIN_A, "claims-triage") is None


@pytest.mark.parametrize("count", [0, 65])
async def test_member_count_is_one_to_sixty_four(count: int) -> None:
    world = build_world()
    members = tuple(f"commercial:acme:foundry:agent:a-{i}" for i in range(count))
    with pytest.raises(InvalidSchemaError):
        await world.service.create_system(
            STEWARD, DOMAIN_A, system_input(members=members), correlation_id="c1"
        )


async def test_register_moves_draft_to_registered_with_an_audit_record() -> None:
    world = build_world()
    stored = await drafted(world)
    registered = await world.service.register_system(
        STEWARD, DOMAIN_A, "claims-triage", if_match=stored.etag, correlation_id="c2"
    )
    assert registered.system.state == "registered"
    assert registered.system.version == 2
    details = [r.get("outcome", {}) or {} for r in world.audit_records()]
    assert any(d.get("detail") == "system_registered" for d in details)
    with pytest.raises(StaleVersionError):
        await world.service.register_system(
            STEWARD, DOMAIN_A, "claims-triage", if_match=registered.etag, correlation_id="c3"
        )


async def test_retire_is_explicit_and_needs_the_current_etag() -> None:
    world = build_world()
    stored = await drafted(world)
    with pytest.raises(StaleVersionError):
        await world.service.retire_system(
            STEWARD, DOMAIN_A, "claims-triage", if_match='"old"', correlation_id="c2"
        )
    retired = await world.service.retire_system(
        STEWARD, DOMAIN_A, "claims-triage", if_match=stored.etag, correlation_id="c3"
    )
    assert retired.system.state == "retired"
    # Members are untouched: the register has no catalog write path at all.
    assert [m.root for m in retired.system.member_ids] == [AGENT_A, DEPLOY_A]
    with pytest.raises(StaleVersionError):
        await world.service.update_system(
            STEWARD,
            DOMAIN_A,
            "claims-triage",
            system_input(),
            if_match=retired.etag,
            correlation_id="c4",
        )


async def test_update_rechecks_members_and_bumps_the_version() -> None:
    world = build_world()
    stored = await drafted(world)
    with pytest.raises(InvalidSchemaError):
        await world.service.update_system(
            STEWARD,
            DOMAIN_A,
            "claims-triage",
            system_input(members=(AGENT_HIDDEN,)),
            if_match=stored.etag,
            correlation_id="c2",
        )
    updated = await world.service.update_system(
        STEWARD,
        DOMAIN_A,
        "claims-triage",
        system_input(members=(AGENT_A,)),
        if_match=stored.etag,
        correlation_id="c3",
    )
    assert updated.system.version == 2
    assert [m.root for m in updated.system.member_ids] == [AGENT_A]


async def test_a_duplicate_id_is_refused() -> None:
    world = build_world()
    await drafted(world)
    with pytest.raises(StaleVersionError) as caught:
        await drafted(world)
    assert caught.value.reason == "ai_system_exists"


async def test_viewers_and_outsiders_cannot_manage() -> None:
    world = build_world()
    with pytest.raises(ForbiddenError):
        await world.service.create_system(VIEWER, DOMAIN_A, system_input(), correlation_id="c")
    with pytest.raises(ForbiddenError):
        await world.service.create_system(OUTSIDER, DOMAIN_A, system_input(), correlation_id="c")
    # Viewers read.
    await drafted(world)
    listed = await world.service.list_systems(VIEWER, DOMAIN_A, correlation_id="c")
    assert [s.system.ai_system_id.root for s in listed] == ["claims-triage"]


async def test_admin_may_draft() -> None:
    world = build_world()
    stored = await drafted(world, ADMIN)
    assert stored.system.state == "draft"


async def test_a_foreign_id_is_not_found_and_a_denial_is_recorded() -> None:
    world = build_world()
    await drafted(world)
    with pytest.raises(NotFoundError):
        await world.service.get_system(STEWARD, DOMAIN_A, "someone-elses", correlation_id="c")
    denied = [r for r in world.audit_records() if r["kind"] == "denied"]
    assert denied and denied[-1]["denial"]["code"] == "not_found"
    # The id of another domain's system is not found in this one.
    other = await world.service.create_system(
        STEWARD,
        "commercial:acme:catalog:domain:b",
        system_input("payroll", members=(AGENT_B,)),
        correlation_id="c",
    )
    assert other.system.domain_id.root.endswith(":b")
    with pytest.raises(NotFoundError):
        await world.service.get_system(STEWARD, DOMAIN_A, "payroll", correlation_id="c")


async def test_audit_carries_no_intended_use_text() -> None:
    world = build_world()
    await drafted(world)
    assert "Customer-authored intended use text" not in world.audit_text()
