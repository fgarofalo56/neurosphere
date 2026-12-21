"""PRP-133 AC "Rollback": undo closes with a comment; a ticket is never deleted (GD-29)."""

from __future__ import annotations

from .gi_fakes import FakeGitHub, connector, plan, request_for


async def test_rollback_comments_then_closes_and_never_deletes() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    p = plan()
    applied = await c.apply(request_for(p))
    number = int(applied.rollback_token or "0")
    result = await c.rollback(applied)
    assert result.status == "rolled_back"
    issue = fake.issues[number]
    assert issue["state"] == "closed" and issue["state_reason"] == "not_planned"
    assert len(fake.comments[number]) == 1
    assert "created in error" in fake.comments[number][0]
    assert p.marker in fake.comments[number][0]
    assert all(method != "DELETE" for method, _ in fake.calls)


async def test_rollback_is_idempotent() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    applied = await c.apply(request_for(plan()))
    number = int(applied.rollback_token or "0")
    await c.rollback(applied)
    again = await c.rollback(applied)
    assert again.status == "rolled_back"
    assert len(fake.comments[number]) == 1


async def test_rollback_of_a_missing_issue_is_not_needed() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    applied = await c.apply(request_for(plan()))
    fake.issues.clear()
    assert (await c.rollback(applied)).status == "not_needed"


async def test_rollback_without_a_token_uses_the_version_after() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    applied = await c.apply(request_for(plan()))
    discovered = applied.model_copy(update={"rollback_token": None})
    assert (await c.rollback(discovered)).status == "rolled_back"
