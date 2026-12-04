"""Governance trail assembly (PRP-109 item 2, acceptance criterion 2 at unit level).

In-memory stores only, synthetic ids. A complete chain is ten present steps and a verified audit
chain; each fact removed in turn marks exactly the steps that depend on it ``missing``; a tampered
audit record fails ``verify_chain``; the gathered audit set is bounded at 200 records.
"""

from __future__ import annotations

import asyncio
import copy
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from governance_trail_world import (  # pyright: ignore[reportMissingImports]
    CHECKER,
    MAKER,
    SENTINEL,
    VERSION,
    Include,
    Seeded,
    delivery_for,
    populate,
    without,
)
from govpolicy_api_harness import AUDITOR, FINANCE, GovWorld  # pyright: ignore[reportMissingImports]
from neurosphere_api.governance.trail.models import STEP_NAMES
from neurosphere_core.governance.policy import violation_canonical_id

URL = "/api/v1/governance/trail"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> GovWorld:
    return GovWorld.build(monkeypatch)


def _seed(world: GovWorld, monkeypatch: pytest.MonkeyPatch, include: Include) -> Seeded:
    return asyncio.run(populate(world, monkeypatch, include))


def _trail(world: GovWorld, seeded: Seeded) -> dict[str, Any]:
    response = world.client.get(
        URL, params={"violation_id": seeded.violation_id}, headers=world.auth(AUDITOR)
    )
    assert response.status_code == 200, response.text
    return response.json()


def _by_step(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["step"]: s for s in body["steps"]}


def test_complete_chain_is_ten_present_steps_with_a_verified_chain(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, Include())
    body = _trail(world, seeded)

    assert body["violation_id"] == seeded.violation_id
    assert body["domain_id"] == FINANCE
    assert [s["step"] for s in body["steps"]] == list(STEP_NAMES)
    assert [s["status"] for s in body["steps"]] == ["present"] * 10
    assert body["complete"] is True
    assert body["chain_verified"] is True
    assert body["truncated"] is False

    steps = _by_step(body)
    for name, step in steps.items():
        assert step["at"], name
        assert step["refs"], name
        # Every step except the pure object ones carries audit records; actors are pseudonyms.
        if name != "violation_opened":
            assert step["audit_ids"], name
    assert steps["violation_opened"]["audit_ids"] == [seeded.open_audit_id]
    assert steps["notified"]["audit_ids"] == [seeded.open_audit_id]
    assert steps["fix_proposed"]["actor"] == MAKER
    assert steps["fix_approved"]["actor"] == CHECKER
    assert steps["fix_proposed"]["refs"] == [seeded.suspend_intent_id]
    assert steps["approved"]["refs"] == [seeded.approve_intent_id]
    assert set(steps["captured"]["refs"]) == set(seeded.interaction_ids)
    assert steps["registered"]["refs"] == [VERSION]
    assert steps["violation_resolved"]["refs"][0].endswith(seeded.violation_id)


# step removed -> steps that become missing (a step that shares a source with another goes with it)
_MISSING = [
    pytest.param(without(submit_audit=False), {"registered"}, id="registered"),
    # The submission audit record is found through the approve intent's correlation id.
    pytest.param(without(approve_intent=False), {"registered", "approved"}, id="approved"),
    pytest.param(without(interactions=False), {"captured", "classified"}, id="captured"),
    pytest.param(without(findings=False), {"classified"}, id="classified"),
    pytest.param(without(open_audit=False), set(), id="violation_opened"),
    pytest.param(without(delivery=False), {"notified"}, id="notified"),
    pytest.param(
        without(suspend_intent=False),
        {"fix_proposed", "fix_approved", "fix_verified"},
        id="fix_proposed",
    ),
    pytest.param(without(decision=False), {"fix_approved"}, id="fix_approved"),
    pytest.param(without(suspend_succeeded=False), {"fix_verified"}, id="fix_verified"),
    pytest.param(without(resolved=False), {"violation_resolved"}, id="violation_resolved"),
]


@pytest.mark.parametrize(("include", "missing"), _MISSING)
def test_each_step_missing_in_turn_is_reported_never_synthesized(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch, include: Include, missing: set[str]
) -> None:
    body = _trail(world, _seed(world, monkeypatch, include))
    statuses = {s["step"]: s["status"] for s in body["steps"]}

    assert {name for name, status in statuses.items() if status == "missing"} == missing
    assert {status for status in statuses.values()} <= {"present", "missing"}
    assert body["complete"] is not bool(missing)
    for step in body["steps"]:
        if step["status"] == "missing":
            assert (step["at"], step["actor"], step["audit_ids"], step["refs"]) == (
                None,
                None,
                [],
                [],
            )


def test_violation_opened_stays_present_without_its_audit_record(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The violation is the pivot of the trail, so that step can lack audit ids but not exist."""
    body = _trail(world, _seed(world, monkeypatch, without(open_audit=False)))
    step = _by_step(body)["violation_opened"]
    assert step["status"] == "present"
    assert step["audit_ids"] == []


def test_a_failed_executor_readback_is_failed_not_missing(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, Include())
    stored = asyncio.run(world.intents.get("contoso", FINANCE, seeded.suspend_intent_id or ""))
    assert stored is not None and stored.execution is not None
    broken = stored.model_copy(
        update={"execution": stored.execution.model_copy(update={"verify_matched": False})}
    )
    asyncio.run(world.intents.replace(broken, if_match=stored.etag or ""))

    body = _trail(world, seeded)
    steps = _by_step(body)
    assert steps["fix_verified"]["status"] == "failed"
    assert steps["fix_approved"]["status"] == "present"
    assert body["complete"] is False


def test_a_dead_delivery_is_failed(world: GovWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    seeded = _seed(world, monkeypatch, without(delivery=False))
    outbox = world.composed.app.state.notifications.store
    canonical = violation_canonical_id("commercial", "contoso", seeded.violation_id)
    row = delivery_for(canonical, None, datetime.now(UTC))
    dead = row.model_copy(update={"status": "dead_lettered", "delivered_at": None})
    asyncio.run(outbox.create_if_absent(dead))

    assert _by_step(_trail(world, seeded))["notified"]["status"] == "failed"


def test_an_absent_component_makes_its_steps_missing_not_an_error(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, Include())
    state = world.composed.app.state
    state.notifications = None
    state.interaction_explorer = None
    state.intent_store = None

    body = _trail(world, seeded)
    statuses = {s["step"]: s["status"] for s in body["steps"]}
    assert statuses["notified"] == "missing"
    assert statuses["captured"] == statuses["classified"] == "missing"
    assert statuses["approved"] == statuses["fix_proposed"] == "missing"
    assert statuses["violation_opened"] == "present"
    assert body["complete"] is False


def test_an_unconfigured_audit_search_leaves_the_chain_unverified(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, Include())
    world.composed.app.state.audit_search_store = None
    body = _trail(world, seeded)
    assert body["chain_verified"] is False
    assert all(s["audit_ids"] == [] for s in body["steps"])
    assert body["steps"][4]["status"] == "present"


def test_a_tampered_audit_record_fails_chain_verification(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, Include())
    assert _trail(world, seeded)["chain_verified"] is True

    documents = seeded.audit_store.raw_documents(seeded.policy_chain)
    target = next(d for d in documents if d["operation"] == "govpolicy.violation_open")
    forged = copy.deepcopy(target)
    forged["actor"]["principal_pseudonym"] = "someone-else"  # the stored hash no longer matches
    seeded.audit_store.simulate_overwrite(seeded.policy_chain, target["sequence"], forged)

    body = _trail(world, seeded)
    assert body["chain_verified"] is False
    # The steps are still reported from the stores; only the audit verdict changes.
    assert [s["status"] for s in body["steps"]] == ["present"] * 10


def test_a_tampered_record_that_no_longer_parses_is_unverified_not_a_500(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, Include())
    documents = seeded.audit_store.raw_documents(seeded.domain_chain)
    target = next(d for d in documents if d["operation"] == "action.draft")
    forged = copy.deepcopy(target)
    forged["audit_id"] = "not-a-uuid"
    seeded.audit_store.simulate_overwrite(seeded.domain_chain, target["sequence"], forged)

    body = _trail(world, seeded)
    assert body["chain_verified"] is False


def test_gathered_audit_records_are_capped_at_200_and_flagged_truncated(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Three interactions with 100 capture records each: 300 matching records, 200 kept.
    include = Include(interaction_count=3, capture_replays=100)
    seeded = _seed(world, monkeypatch, include)
    body = _trail(world, seeded)

    steps = _by_step(body)
    assert body["truncated"] is True
    assert len(steps["captured"]["audit_ids"]) <= 200
    gathered = {a for s in body["steps"] for a in s["audit_ids"]}
    capture_ids = set(steps["captured"]["audit_ids"])
    assert len(capture_ids) > 100  # the cap cut the third interaction, not the first two
    assert len(gathered) <= 200
    assert body["complete"] is True  # a cut does not hide a step that is present


def test_the_response_never_carries_interaction_content(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = _seed(world, monkeypatch, Include())
    response = world.client.get(
        URL, params={"violation_id": seeded.violation_id}, headers=world.auth(AUDITOR)
    )
    assert response.status_code == 200
    assert SENTINEL in set(seeded.interactions.bodies.values())  # the body is stored...
    assert SENTINEL not in response.text  # ...and never returned
    assert seeded.interactions.content_reads == 0  # ...nor read
    assert uuid.UUID(seeded.violation_id)
