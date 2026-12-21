"""PRP-133 AC "Idempotency": a lost create response never yields a second issue.

Primary guards: the executor never repeats an apply, and the connector records the number before
returning. After a lost response the marker search is the best-effort second guard; when search
has not indexed the issue, verify reports a mismatch (the executor then fails the intent for the
operator) and still nothing is created twice.
"""

from __future__ import annotations

import pytest
from neurosphere_connector_github_issues import InMemoryTicketRecords
from neurosphere_core.errors import DependencyTransientError

from .gi_fakes import FakeGitHub, connector, plan, request_for


async def test_retry_after_a_lost_response_finds_the_issue_by_marker() -> None:
    fake = FakeGitHub(lose_create_response=True)
    c = connector(fake)
    request = request_for(plan())
    with pytest.raises(DependencyTransientError):
        await c.apply(request)
    assert fake.created() == 1
    # The executor never re-applies; it verifies to discover the outcome.
    verified = await c.verify(request)
    assert verified.matched
    # Even a caller that did retry apply gets the same issue, not a second one.
    again = await c.apply(request)
    assert fake.created() == 1
    assert again.version_after == verified.observed_version


async def test_lost_response_and_unindexed_search_is_a_mismatch_not_a_duplicate() -> None:
    fake = FakeGitHub(lose_create_response=True, search_indexed=False)
    c = connector(fake)
    request = request_for(plan())
    with pytest.raises(DependencyTransientError):
        await c.apply(request)
    verified = await c.verify(request)
    assert not verified.matched
    assert fake.created() == 1


async def test_recorded_number_survives_and_prevents_a_second_create() -> None:
    fake = FakeGitHub(search_indexed=False)
    records = InMemoryTicketRecords()
    request = request_for(plan())
    first = await connector(fake, records=records).apply(request)
    # A second connector instance over the same records (another pass of the same worker).
    second = await connector(fake, records=records).apply(request)
    assert first.version_after == second.version_after
    assert fake.created() == 1


async def test_a_different_marker_is_a_different_ticket() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    await c.apply(request_for(plan("a")))
    await c.apply(request_for(plan("b")))
    assert fake.created() == 2
