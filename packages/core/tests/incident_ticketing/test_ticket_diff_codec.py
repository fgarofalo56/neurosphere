"""PRP-133 AC "Executor path": the diff binds the exact ticket; hand-built diffs are refused."""

from __future__ import annotations

import pytest
from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.incidents.ticketing import (
    TICKET_DIFF_INVALID,
    UNDO_STATEMENT,
    TicketPlan,
    build_ticket_plan,
    plan_from_diff,
    ticket_diff,
    ticket_target_version,
)

from .ticket_world import DEEP_LINK, HOST, KEY, REPOSITORY, REQUESTER, only_agent_a, open_incident


async def _plan() -> TicketPlan:
    _, stored = await open_incident()
    return await build_ticket_plan(
        stored,
        rule_name="Critical violations",
        visible=only_agent_a,
        deep_link=DEEP_LINK,
        requester_id=REQUESTER,
        idempotency_key=KEY,
        host=HOST,
        repository=REPOSITORY,
    )


def _replace(diff: ProposedDiff, path: str, value: object) -> ProposedDiff:
    ops = [
        PatchOperation(op="add", path=op.path, value=value if op.path == path else op.value)
        for op in diff.operations
    ]
    return ProposedDiff(format="json_patch", operations=ops)


async def test_round_trip_and_visible_undo_statement() -> None:
    plan = await _plan()
    diff = ticket_diff(plan)
    values = {op.path: op.value for op in diff.operations}
    assert values["/ticket/repository"] == REPOSITORY
    assert values["/ticket/title"] == plan.draft.title
    assert values["/ticket/body"] == plan.draft.body
    assert values["/ticket/labels"] == []
    assert values["/ticket/undo"] == UNDO_STATEMENT
    assert "never deleted" in UNDO_STATEMENT
    assert plan_from_diff(diff) == plan
    assert ticket_target_version(plan).startswith("ticket-v1-")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("/ticket/body", "free text the approver never saw"),
        ("/ticket/title", "something else"),
        ("/ticket/labels", ["urgent"]),
        ("/ticket/state", "closed"),
        ("/ticket/undo", "delete it"),
        ("/ticket/repository", "not a repository"),
        ("/ticket/host", "https://api.github.com"),
        ("/ticket/marker", "nsticket" + "f" * 32),
        ("/ticket/facts", {"incident_id": "x"}),
    ],
)
async def test_tampered_diffs_are_refused_without_echo(path: str, value: object) -> None:
    diff = _replace(ticket_diff(await _plan()), path, value)
    with pytest.raises(InvalidSchemaError) as caught:
        plan_from_diff(diff)
    assert caught.value.reason == TICKET_DIFF_INVALID
    assert str(value) not in repr(caught.value.errors)


async def test_tampered_facts_must_still_render_the_same_body() -> None:
    plan = await _plan()
    facts = plan.facts.model_dump(mode="json")
    facts["severity"] = "low"
    with pytest.raises(InvalidSchemaError):
        plan_from_diff(_replace(ticket_diff(plan), "/ticket/facts", facts))


async def test_extra_or_missing_operations_are_refused() -> None:
    diff = ticket_diff(await _plan())
    extra = ProposedDiff(
        format="json_patch",
        operations=[*diff.operations, PatchOperation(op="add", path="/ticket/assignees", value=[])],
    )
    with pytest.raises(InvalidSchemaError):
        plan_from_diff(extra)
    with pytest.raises(InvalidSchemaError):
        plan_from_diff(ProposedDiff(format="json_patch", operations=diff.operations[:-1]))
    removing = ProposedDiff(
        format="json_patch",
        operations=[PatchOperation(op="remove", path="/ticket/body"), *diff.operations[1:]],
    )
    with pytest.raises(InvalidSchemaError):
        plan_from_diff(removing)
