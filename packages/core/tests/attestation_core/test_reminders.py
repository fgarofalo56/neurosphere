"""plan_reminders and the dedup keys (PRP-130 criterion 5)."""

from __future__ import annotations

from datetime import UTC, datetime

from neurosphere_contracts.risk.v1.attestation import Attestation
from neurosphere_core.catalog.attestation import ObligationMeta, plan_campaign, plan_reminders
from neurosphere_core.catalog.attestation.models import Obligation
from neurosphere_core.catalog.attestation.reminders import due_dedup_key, overdue_dedup_key

from .attestation_basics import agent, campaign, person_owner

C = campaign(cadence_days=30)
BASE = plan_campaign(C, [agent("a1", (person_owner("o", "1"),))], cycle=1)[0]


def _with(obligation: Obligation, **meta: object) -> Obligation:
    return Obligation(
        attestation=obligation.attestation,
        meta=ObligationMeta.model_validate({**obligation.meta.model_dump(), **meta}),
    )


def test_nothing_is_due_before_the_first_offset() -> None:
    plan = plan_reminders(BASE, C, datetime(2026, 12, 5, tzinfo=UTC))
    assert (plan.offsets, plan.become_overdue, plan.escalate) == ((), False, False)


def test_offsets_come_due_once_and_sent_ones_are_skipped() -> None:
    assert plan_reminders(BASE, C, datetime(2026, 12, 14, tzinfo=UTC)).offsets == (7,)
    both = plan_reminders(BASE, C, datetime(2026, 12, 19, 12, tzinfo=UTC))
    assert both.offsets == (7, 1)
    sent = _with(BASE, reminders_sent=(7,))
    assert plan_reminders(sent, C, datetime(2026, 12, 19, 12, tzinfo=UTC)).offsets == (1,)


def test_past_due_becomes_overdue_then_escalates_once() -> None:
    assert plan_reminders(BASE, C, datetime(2026, 12, 20, tzinfo=UTC)).become_overdue
    body = {**BASE.attestation.model_dump(mode="json"), "status": "overdue"}
    overdue = Obligation(attestation=Attestation.model_validate(body), meta=BASE.meta)
    assert not plan_reminders(overdue, C, datetime(2026, 12, 25, tzinfo=UTC)).escalate
    assert plan_reminders(overdue, C, datetime(2026, 12, 27, tzinfo=UTC)).escalate
    linked = _with(overdue, review_item_id="x" * 36)
    assert not plan_reminders(linked, C, datetime(2026, 12, 28, tzinfo=UTC)).escalate


def test_dedup_keys_carry_the_cycle() -> None:
    second = _with(BASE, cycle=2)
    assert due_dedup_key(BASE, 7) != due_dedup_key(second, 7)
    assert overdue_dedup_key(BASE) != overdue_dedup_key(second)
