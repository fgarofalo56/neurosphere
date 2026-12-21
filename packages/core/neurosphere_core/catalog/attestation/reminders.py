"""Pure reminder, overdue and escalation planning (PRP-130 item 2).

:func:`plan_reminders` says what is due for ONE open obligation at ``now``. It changes nothing: the
worker publishes (de-duplicated by key), records, and escalates. Reminders are at-least-once;
the keys carry the campaign, subject, cycle and offset, so a rerun, a second worker and a cadence
repeat each map to their own key.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from neurosphere_core.catalog.attestation.models import AttestationCampaign, Obligation, parse_ts

__all__ = ["ReminderPlan", "due_dedup_key", "overdue_dedup_key", "plan_reminders"]


@dataclass(frozen=True, slots=True)
class ReminderPlan:
    offsets: tuple[int, ...] = ()
    """Reminder offsets (days before due) that are due and not yet recorded as sent."""
    become_overdue: bool = False
    escalate: bool = False


def due_dedup_key(obligation: Obligation, offset: int) -> str:
    meta = obligation.meta
    return f"attestation:{obligation.attestation_id}:c{meta.cycle}:due:{offset}"


def overdue_dedup_key(obligation: Obligation) -> str:
    return f"attestation:{obligation.attestation_id}:c{obligation.meta.cycle}:overdue"


def plan_reminders(
    obligation: Obligation, campaign: AttestationCampaign, now: datetime
) -> ReminderPlan:
    due = parse_ts(obligation.attestation.due_at.root)
    if obligation.status == "pending":
        if now >= due:
            return ReminderPlan(become_overdue=True)
        sent = set(obligation.meta.reminders_sent)
        offsets = tuple(
            o
            for o in campaign.reminder_offsets_days
            if o not in sent and now >= due - timedelta(days=o)
        )
        return ReminderPlan(offsets=offsets)
    if obligation.status == "overdue":
        late = now >= due + timedelta(days=campaign.escalation_days)
        return ReminderPlan(escalate=late and obligation.meta.review_item_id is None)
    return ReminderPlan()
