"""PRP-133 ACs "Executor path" (dry run) and "Verify" against a fake GitHub."""

from __future__ import annotations

from neurosphere_connector.write import WriteTargetRegistry

from .gi_fakes import (
    REPOSITORY,
    TOKEN_VALUE,
    FakeGitHub,
    StaticReader,
    connector,
    plan,
    request_for,
)


async def test_dry_run_returns_the_exact_issue_and_touches_nothing() -> None:
    fake = FakeGitHub()
    reader = StaticReader()
    c = connector(fake, reader)
    p = plan()
    request = request_for(p)
    result = await c.dry_run(request)
    assert result.planned_diff == request.proposed_diff
    assert result.target_version == request.target_version and result.would_change
    values = {op.path: op.value for op in result.planned_diff.operations}
    assert values["/ticket/repository"] == REPOSITORY
    assert values["/ticket/title"] == p.draft.title
    assert values["/ticket/body"] == p.draft.body
    assert values["/ticket/labels"] == []
    assert "never deleted" in str(values["/ticket/undo"])
    assert fake.calls == [] and reader.reads == 0


async def test_apply_sends_the_approved_bytes_and_verify_reads_back_by_number() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    p = plan()
    request = request_for(p)
    applied = await c.apply(request)
    number = int(applied.rollback_token or "0")
    assert applied.version_after == f"issue-{number}"
    assert fake.issues[number]["body"] == p.draft.body
    assert fake.issues[number]["title"] == p.draft.title
    headers = fake.headers[-1]
    assert headers["x-github-api-version"] == "2022-11-28"
    assert headers["accept"] == "application/vnd.github+json"
    assert headers["user-agent"]
    assert headers["authorization"] == f"Bearer {TOKEN_VALUE}"

    fake.calls.clear()
    verified = await c.verify(request)
    assert verified.matched, verified.mismatched_paths
    assert verified.observed_version == f"issue-{number}"
    # Verify read the issue by number; no search was needed.
    assert fake.calls == [("GET", f"/repos/{REPOSITORY}/issues/{number}")]
    assert "body" not in verified.observed_state["ticket"]


async def test_a_changed_issue_is_a_mismatch() -> None:
    fake = FakeGitHub(edit_after_create={"title": "edited by someone"})
    c = connector(fake)
    request = request_for(plan())
    await c.apply(request)
    verified = await c.verify(request)
    assert not verified.matched
    assert verified.mismatched_paths == ("/ticket/title",)


async def test_a_closed_or_deleted_issue_is_a_mismatch() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    request = request_for(plan())
    applied = await c.apply(request)
    number = int(applied.rollback_token or "0")
    fake.issues[number]["state"] = "closed"
    assert not (await c.verify(request)).matched
    del fake.issues[number]
    missing = await c.verify(request)
    assert not missing.matched
    assert all(not check.verifiable for check in missing.checks)


async def test_registry_accepts_the_connector_for_ticket_create() -> None:
    registry = WriteTargetRegistry()
    registry.register(connector(FakeGitHub()))
    assert registry.supports("github-issues", "ticket_create")
    assert not registry.supports("github-issues", "budget_cap_change")
