"""Issue 411: an expiry sweep reads past held and not-due records, in bounded steps."""

from __future__ import annotations

from datetime import timedelta

import pytest
from neurosphere_core.lifecycle import JobStatus, LegalHold, TargetRecord
from neurosphere_core.lifecycle import engine as engine_module
from neurosphere_core.lifecycle.models import LifecycleOutcome
from pydantic import ValidationError

from .lifecycle_helpers import NOW, Rig, make_ctx, make_rig, record

EXPIRED = 1000


async def _sweep(rig: Rig, limit: int = 100) -> list[LifecycleOutcome]:
    return await rig.engine.sweep_expiry(
        make_ctx(), target=rig.target, data_class="telemetry", limit=limit
    )


def _deleted(outcomes: list[LifecycleOutcome]) -> int:
    return sum(1 for o in outcomes if o.status is JobStatus.COMPLETED)


async def test_held_records_do_not_starve_later_expiries() -> None:
    rig = make_rig()
    for i in range(150):
        rig.target.put(record(f"held-{i:03d}", age_days=EXPIRED, subject_id="subj-held"))
    for i in range(5):
        rig.target.put(record(f"zlast-{i}", age_days=EXPIRED))
    await rig.holds.place(
        LegalHold.model_validate(
            {"reason_code": "litigation", "placed_at": NOW, "subject_id": "subj-held"}
        )
    )
    outcomes = await _sweep(rig)
    assert _deleted(outcomes) == 5
    assert len(rig.target.records) == 150
    assert not any(name.startswith("zlast") for name in rig.target.records)


async def test_records_that_are_not_due_do_not_starve_later_expiries() -> None:
    rig = make_rig()
    for i in range(150):
        rig.target.put(record(f"fresh-{i:03d}", age_days=40))
    rig.target.put(record("zlast", age_days=EXPIRED))
    assert _deleted(await _sweep(rig)) == 1
    assert "zlast" not in rig.target.records


async def test_one_sweep_expires_at_most_its_limit() -> None:
    rig = make_rig()
    for i in range(25):
        rig.target.put(record(f"r-{i:03d}", age_days=EXPIRED))
    sizes = [_deleted(await _sweep(rig, limit=10)) for _ in range(3)]
    assert sizes == [10, 10, 5]
    assert rig.target.records == {}


async def test_a_dry_run_moves_on_instead_of_reporting_the_same_page() -> None:
    rig = make_rig(mode="dry_run")
    for i in range(20):
        rig.target.put(record(f"r-{i:03d}", age_days=EXPIRED))
    before = len(await rig.audit_records())
    first, second = await _sweep(rig, limit=10), await _sweep(rig, limit=10)
    assert [len(first), len(second)] == [10, 10]
    subjects = [
        r.subject.target.canonical_id
        for r in await rig.audit.read_range("lifecycle.contoso", limit=500)
        if r.subject is not None and r.kind == "after"
    ]
    assert len(set(subjects)) == 20  # every record once, not the first ten twice
    assert len(await rig.audit_records()) - before == 40
    # The second sweep stopped at the last record; the next one starts over.
    assert len(await _sweep(rig, limit=10)) == 10
    assert len(rig.target.records) == 20


async def test_the_page_cap_ends_a_sweep_and_the_next_one_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(engine_module, "_MAX_SWEEP_PAGES", 3)
    rig = make_rig()
    for i in range(70):
        rig.target.put(record(f"fresh-{i:03d}", age_days=40))
    rig.target.put(record("zlast", age_days=EXPIRED))
    assert [_deleted(await _sweep(rig, limit=10)) for _ in range(3)] == [0, 0, 1]
    assert len(await _sweep(rig, limit=10)) == 30  # from the first record again


async def test_positions_of_two_classes_are_separate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "_MAX_SWEEP_PAGES", 1)
    rig = make_rig()
    for i in range(4):
        rig.target.put(record(f"t-{i}", age_days=40))
        rig.target.put(record(f"c-{i}", age_days=40, data_class="conversation_default"))

    async def sweep(data_class: str) -> int:
        found = await rig.engine.sweep_expiry(
            make_ctx(), target=rig.target, data_class=data_class, limit=3
        )
        return len(found)

    assert [await sweep("telemetry"), await sweep("conversation_default")] == [3, 3]
    assert [await sweep("telemetry"), await sweep("conversation_default")] == [1, 1]


async def test_dry_run_of_a_record_past_its_own_expiry_deletes_nothing() -> None:
    """Inside the class rule (365 days) but past the expiry the record carries itself."""
    rig = make_rig(mode="dry_run")
    rig.target.put(
        record("r1", age_days=40).model_copy(update={"expires_at": NOW - timedelta(days=1)})
    )
    (outcome,) = await _sweep(rig)
    assert outcome.dry_run is True
    assert outcome.reason == "dry_run:would_delete"
    assert "r1" in rig.target.records
    assert rig.target.delete_calls == 0


def test_a_naive_expiry_is_refused() -> None:
    fields = record("r1", age_days=40).model_dump()
    with pytest.raises(ValidationError):
        TargetRecord.model_validate({**fields, "expires_at": NOW.replace(tzinfo=None)})
