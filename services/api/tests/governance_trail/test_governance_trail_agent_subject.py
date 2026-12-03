"""Governance trail for a violation whose subject is the AGENT (PRP-109 item 4b, defect D2).

Real captures carry ``agent_id`` (the telemetry ``canonical_agent_id``) and no
``agent_version_id``, so a ``content_rule`` violation names the agent. The trail must still find
the version for ``registered``/``approved``: from the fix intent naming the violation, else from
the single version of that agent targeted by an approve intent (catalog-confirmed). Anything
ambiguous or unconfirmable is ``missing``, never a guess.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from governance_trail_world import (  # pyright: ignore[reportMissingImports]
    AGENT,
    CLOUD,
    CUSTOMER,
    VERSION,
    Include,
    Seeded,
    install_catalog,
    populate,
)
from govpolicy_api_harness import AUDITOR, FINANCE, GovWorld  # pyright: ignore[reportMissingImports]
from neurosphere_core.actions.models import StoredIntent

URL = "/api/v1/governance/trail"
OTHER_AGENT = f"{CLOUD}:{CUSTOMER}:neurosphere:agent:other-bot"
OTHER_DOMAIN = f"{CLOUD}:{CUSTOMER}:neurosphere:domain:sales"
VERSION_2 = f"{CLOUD}:{CUSTOMER}:neurosphere:agent_version:support-bot-v2"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> GovWorld:
    return GovWorld.build(monkeypatch)


def _seed(world: GovWorld, monkeypatch: pytest.MonkeyPatch, **flags: Any) -> Seeded:
    include = Include(subject_agent=True, **flags)
    return asyncio.run(populate(world, monkeypatch, include))


def _statuses(world: GovWorld, seeded: Seeded) -> dict[str, dict[str, Any]]:
    response = world.client.get(
        URL, params={"violation_id": seeded.violation_id}, headers=world.auth(AUDITOR)
    )
    assert response.status_code == 200, response.text
    return {s["step"]: s for s in response.json()["steps"]}


def _catalog(
    world: GovWorld, versions: dict[str, tuple[str, str]], *, auditor_reads: bool = True
) -> Any:
    return asyncio.run(install_catalog(world, versions, auditor_reads=auditor_reads))


def _add_approve_intent(world: GovWorld, seeded: Seeded, target: str) -> None:
    """A second ``agent_version_approve`` intent, for another version."""
    assert seeded.approve_intent_id is not None
    stored = asyncio.run(world.intents.get(CUSTOMER, FINANCE, seeded.approve_intent_id))
    assert stored is not None
    doc = stored.model_dump(mode="json", by_alias=True)
    doc["intent"]["intent_id"] = str(uuid.uuid4())
    doc["intent"]["idempotency_key"] = "trail-" + uuid.uuid4().hex
    doc["intent"]["target"]["canonical_id"] = target
    doc.pop("etag", None)
    asyncio.run(world.intents.create(StoredIntent.model_validate(doc)))


def test_the_violation_names_the_agent_and_interactions_carry_no_version(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch)
    stored = asyncio.run(world.plane.violations.get(CUSTOMER, FINANCE, seeded.violation_id))
    assert stored is not None
    assert stored.violation.subject.canonical_id == AGENT
    assert stored.violation.subject.entity_type == "agent"
    record = asyncio.run(
        seeded.interactions.get_metadata(CUSTOMER, FINANCE, seeded.interaction_ids[0])
    )
    assert record is not None
    assert record.model_dump(mode="json")["agent_id"] == AGENT
    assert record.agent_version_id is None


def test_the_fix_intent_maps_the_agent_to_its_version_and_all_ten_steps_are_present(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch)
    _catalog(world, {VERSION: (AGENT, FINANCE)})
    steps = _statuses(world, seeded)

    assert {name: s["status"] for name, s in steps.items()} == dict.fromkeys(steps, "present")
    assert steps["registered"]["refs"] == [VERSION]
    assert steps["approved"]["refs"] == [seeded.approve_intent_id]


def test_the_fix_intent_target_is_used_when_the_catalog_hides_it(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catalog hidden from the auditor: the suspend intent naming the violation is an explicit
    link (the harness auditor, like a real security auditor, may lack catalog domains)."""
    seeded = _seed(world, monkeypatch)
    _catalog(world, {VERSION: (AGENT, FINANCE)}, auditor_reads=False)
    steps = _statuses(world, seeded)
    assert steps["registered"]["status"] == "present"
    assert steps["approved"]["status"] == "present"


def test_before_the_fix_the_single_approved_version_of_the_agent_is_found(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, suspend_intent=False)
    _catalog(world, {VERSION: (AGENT, FINANCE)})
    steps = _statuses(world, seeded)

    assert steps["registered"]["status"] == "present"
    assert steps["registered"]["refs"] == [VERSION]
    assert steps["approved"]["status"] == "present"
    assert steps["fix_proposed"]["status"] == "missing"


@pytest.mark.parametrize(
    "versions",
    [
        pytest.param(None, id="no-catalog"),
        pytest.param({}, id="version-not-in-catalog"),
        pytest.param({VERSION: (OTHER_AGENT, FINANCE)}, id="version-of-another-agent"),
    ],
)
def test_an_unconfirmed_version_is_missing_never_guessed(
    world: GovWorld,
    monkeypatch: pytest.MonkeyPatch,
    versions: dict[str, tuple[str, str]] | None,
) -> None:
    seeded = _seed(world, monkeypatch, suspend_intent=False)
    if versions is not None:
        _catalog(world, versions)
    steps = _statuses(world, seeded)
    assert steps["registered"]["status"] == "missing"
    assert steps["approved"]["status"] == "missing"
    assert steps["captured"]["status"] == "present"


def test_two_approved_versions_of_the_agent_are_ambiguous_and_missing(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, suspend_intent=False)
    _add_approve_intent(world, seeded, VERSION_2)
    _catalog(world, {VERSION: (AGENT, FINANCE), VERSION_2: (AGENT, FINANCE)})
    steps = _statuses(world, seeded)
    assert steps["registered"]["status"] == "missing"
    assert steps["approved"]["status"] == "missing"


def test_a_fix_targeting_another_agents_version_is_refused(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The catalog says the suspended version is not this agent's: no link, and the approve
    intents (same version) do not confirm one either."""
    seeded = _seed(world, monkeypatch)
    _catalog(world, {VERSION: (OTHER_AGENT, FINANCE)})
    steps = _statuses(world, seeded)
    assert steps["registered"]["status"] == "missing"
    assert steps["approved"]["status"] == "missing"
    assert steps["fix_proposed"]["status"] == "present"


def test_a_catalog_failure_leaves_the_version_unresolved_not_a_500(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, suspend_intent=False)
    catalog = _catalog(world, {VERSION: (AGENT, FINANCE)})

    async def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("catalog unavailable")

    monkeypatch.setattr(catalog, "get_entity", broken)
    steps = _statuses(world, seeded)
    assert steps["registered"]["status"] == "missing"
    assert steps["violation_opened"]["status"] == "present"


def test_a_version_in_another_domain_does_not_match(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, suspend_intent=False)
    monkeypatch.setattr(
        "neurosphere_api.governance.trail.assembler.TrailAssembler._version_owner",
        _owner_in(OTHER_DOMAIN),
    )
    steps = _statuses(world, seeded)
    assert steps["registered"]["status"] == "missing"


def _owner_in(domain: str) -> Any:
    async def owner(_self: Any, _version_id: str) -> tuple[str, str]:
        return AGENT, domain

    return owner
