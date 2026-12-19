"""The real executor runs an approved ``lineage_push`` intent end to end against a fake Unity
store: apply, verify by read-back, rollback on mismatch, advisory when nothing is registered,
and the maker cannot approve their own push (PRP-121 items 4 to 6)."""

from __future__ import annotations

import pytest
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_core.actions.targets import ACTION_CONNECTORS
from neurosphere_core.errors import ForbiddenError
from neurosphere_workers.actions.executor import ActionExecutor
from neurosphere_workers.actions.lineage_push import (
    LineagePushSettings,
    build_lineage_push_targets,
)

from .lineage_target_support import (
    HOST,
    MAKER_ID,
    FakeUnityLineage,
    Harness,
    caller,
)

ON = LineagePushSettings(enabled=True, unity_workspace_host=HOST)


def _executor(h: Harness, api: FakeUnityLineage | None) -> ActionExecutor:
    registry = WriteTargetRegistry()
    build_lineage_push_targets(registry, cloud="commercial", settings=ON, unity_api=api)
    return ActionExecutor(
        h.service,
        registry,
        execution_control=h.control,
        worker_id="exec-lx-1",
        action_connectors=dict(ACTION_CONNECTORS),
    )


async def test_an_approved_push_applies_and_verifies_by_read_back() -> None:
    h, api = Harness(), FakeUnityLineage()
    key = await h.approved()
    report = await _executor(h, api).execute(key)
    assert (report.outcome, report.state) == ("succeeded", "succeeded")
    stored = await h.current(key)
    assert stored.execution is not None and stored.execution.verify_matched is True
    assert len(api.objects) == 1 and len(api.relationships) == 2
    phases = [(e.kind, e.phase) for e in h.auditor.events if e.operation == "action.execute"]
    assert ("before", "applying") in phases and ("after", "applied") in phases
    assert ("after", "verifying") in phases


async def test_a_push_that_did_not_land_rolls_back() -> None:
    h, api = Harness(), FakeUnityLineage(drop_after_create=True)
    key = await h.approved()
    report = await _executor(h, api).execute(key)
    assert report.outcome != "succeeded"
    stored = await h.current(key)
    assert stored.execution is not None and stored.execution.verify_matched is False
    assert api.objects == set() and api.relationships == set()


async def test_without_a_registered_connector_nothing_is_written() -> None:
    h, api = Harness(), FakeUnityLineage()
    key = await h.approved()
    report = await _executor(h, None).execute(key)
    assert report.outcome != "succeeded"
    assert api.writes == []


async def test_the_requester_cannot_approve_their_own_push() -> None:
    h = Harness()
    key, bound, version = await h.awaiting()
    with pytest.raises(ForbiddenError):
        await h.service.apply_approval(
            key,
            caller(MAKER_ID, "b"),
            approved=True,
            approved_confirmation_hash=bound,
            current_target_version=version,
        )
