"""PRP-83: data-subject requests over ``interaction_content`` through the real engine.

Blob and index record go together; a legal hold beats a subject request; a dry run changes
nothing. Outcomes carry reasons and effects only, never content.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from neurosphere_core.lifecycle import (
    ActionKind,
    Effect,
    JobStatus,
    LegalHold,
    LifecycleRequest,
    Rule,
    TargetRef,
)

from .interaction_rig import CONTAINER, Rig, make_ctx, make_rig, principal

PLACED = datetime(2026, 11, 21, tzinfo=UTC)


def _ref(record_id: str) -> TargetRef:
    return TargetRef(target_kind="interaction", container=CONTAINER, record_id=record_id)


async def test_a_subject_hold_defers_erasure_and_keeps_blob_and_index(rig: Rig) -> None:
    alice = principal("alice")
    record_id = await rig.seed(principal_id=alice, text="private text")
    await rig.holds.place(LegalHold(reason_code="litigation", subject_id=alice, placed_at=PLACED))
    outcome = await rig.engine.submit(
        LifecycleRequest(action=ActionKind.ERASE_SUBJECT, subject_id=alice), make_ctx()
    )
    assert outcome.status is JobStatus.QUEUED
    assert outcome.blocked_by is Rule.LEGAL_HOLD
    assert rig.has_blob(record_id) and rig.has_index(record_id)
    assert "private text" not in outcome.model_dump_json()


async def test_a_domain_scoped_record_hold_beats_a_delete_request(rig: Rig) -> None:
    record_id = await rig.seed(principal_id=principal("bob"))
    await rig.holds.place(
        LegalHold(reason_code="litigation", record_id=record_id, placed_at=PLACED)
    )
    outcome = await rig.engine.submit(
        LifecycleRequest(action=ActionKind.DELETE, target=_ref(record_id)), make_ctx()
    )
    assert outcome.blocked_by is Rule.LEGAL_HOLD
    assert rig.has_blob(record_id) and rig.has_index(record_id)


async def test_pseudonymize_drops_the_blob_and_clears_the_subject_together(rig: Rig) -> None:
    carol = principal("carol")
    record_id = await rig.seed(principal_id=carol)
    outcome = await rig.engine.submit(
        LifecycleRequest(action=ActionKind.PSEUDONYMIZE, target=_ref(record_id)), make_ctx()
    )
    assert outcome.status is JobStatus.COMPLETED
    assert outcome.effect is Effect.PSEUDONYMIZED
    assert not rig.has_blob(record_id)  # content cannot be pseudonymized in place
    assert rig.has_index(record_id)  # the metadata record stays, without the subject
    assert carol not in outcome.model_dump_json()


async def test_a_delete_removes_blob_and_index_as_one_unit(rig: Rig) -> None:
    record_id = await rig.seed(principal_id=principal("dave"))
    outcome = await rig.engine.submit(
        LifecycleRequest(action=ActionKind.DELETE, target=_ref(record_id)), make_ctx()
    )
    assert outcome.status is JobStatus.COMPLETED and outcome.effect is Effect.DELETED
    assert not rig.has_blob(record_id) and not rig.has_index(record_id)


async def test_a_dry_run_request_changes_nothing(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, mode="dry_run")
    record_id = await rig.seed(principal_id=principal("erin"))
    outcome = await rig.engine.submit(
        LifecycleRequest(action=ActionKind.DELETE, target=_ref(record_id)), make_ctx()
    )
    assert outcome.dry_run is True
    assert rig.has_blob(record_id) and rig.has_index(record_id)
