"""PRP-133 AC "Repository allowlist" and the diff checks on every connector call."""

from __future__ import annotations

import pytest
from neurosphere_connector.write import WriteRequest
from neurosphere_connector_github_issues import REPOSITORY_NOT_ALLOWED
from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError

from .gi_fakes import FakeGitHub, connector, plan, request_for


async def test_another_repository_is_refused_before_any_call() -> None:
    fake = FakeGitHub()
    c = connector(fake)
    other = request_for(plan(repository="someone-else/private-repo"))
    for call in (c.dry_run, c.apply, c.verify):
        with pytest.raises(ForbiddenError) as caught:
            await call(other)
        assert caught.value.reason == REPOSITORY_NOT_ALLOWED
    assert fake.calls == []


async def test_another_host_is_refused() -> None:
    fake = FakeGitHub()
    with pytest.raises(ForbiddenError):
        await connector(fake).apply(request_for(plan(host="api.evil.ghe.com")))
    assert fake.calls == []


async def test_target_must_be_the_incident_the_facts_name() -> None:
    fake = FakeGitHub()
    other = request_for(plan(), canonical="commercial:acme:neurosphere:incident:inc-2")
    with pytest.raises(InvalidSchemaError):
        await connector(fake).apply(other)
    assert fake.calls == []


async def test_target_version_must_be_the_ticket_digest() -> None:
    fake = FakeGitHub()
    good = request_for(plan())
    bad = WriteRequest(
        target=good.target, target_version="ticket-v1-" + "0" * 40, proposed_diff=good.proposed_diff
    )
    with pytest.raises(InvalidSchemaError):
        await connector(fake).dry_run(bad)


async def test_a_free_text_body_is_refused() -> None:
    fake = FakeGitHub()
    good = request_for(plan())
    ops = [
        PatchOperation(
            op="add",
            path=op.path,
            value="anything at all" if op.path == "/ticket/body" else op.value,
        )
        for op in good.proposed_diff.operations
    ]
    bad = WriteRequest(
        target=good.target,
        target_version=good.target_version,
        proposed_diff=ProposedDiff(format="json_patch", operations=ops),
    )
    with pytest.raises(InvalidSchemaError):
        await connector(fake).apply(bad)
    assert fake.calls == []


async def test_a_non_incident_target_is_refused() -> None:
    good = request_for(plan())
    bad = WriteRequest(
        target=TargetRef(canonical_id=good.target.canonical_id, entity_type="model_deployment"),
        target_version=good.target_version,
        proposed_diff=good.proposed_diff,
    )
    with pytest.raises(InvalidSchemaError):
        await connector(FakeGitHub()).dry_run(bad)
