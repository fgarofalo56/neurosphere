"""Activity counts from the Compliance API Activity Feed (verification file). Opt-in.

One read covers one UTC day (``created_at.gte`` and ``created_at.lt``), newest first, paged with
``after_id``. Each activity is reduced in memory to its ``type`` (a count per type) and, for a
``user_actor``, a pseudonym of ``user_id`` (a distinct-actor count). Nothing else is modelled:
``email_address``, ``ip_address``, ``user_agent`` and every type-specific field (chat, file and
project ids, ``filename``, ``title``) are dropped at parse time. The content endpoints (chats,
files, projects, session transcripts) are never named in this package. A partial read (page cap,
unreadable activity, missing cursor) emits nothing for the day.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Final

import httpx
from neurosphere_connector.sinks import Pseudonymizer
from neurosphere_connector.vault import SecretValue
from pydantic import ValidationError

from neurosphere_connector_anthropic_claude.aggregate import utc_day
from neurosphere_connector_anthropic_claude.client import Budget, get_json
from neurosphere_connector_anthropic_claude.hosts import COMPLIANCE_ACTIVITIES_PATH
from neurosphere_connector_anthropic_claude.models import Activity, ActivityPage
from neurosphere_connector_anthropic_claude.reports import Metric, feature_of

__all__ = ["MAX_PAGES", "ActivityDay", "read_day"]

MAX_PAGES: Final = 10
PAGE_SIZE: Final = 1000
UNREADABLE: Final = "compliance_feed_unreadable"
TRUNCATED: Final = "compliance_feed_truncated"
_PREFIX: Final = "activity."


@dataclass(slots=True)
class ActivityDay:
    reason: str | None = None
    by_type: Counter[str] = field(default_factory=Counter)
    users: set[str] = field(default_factory=set)
    users_unknown: bool = False
    seen: set[str] = field(default_factory=set)

    def metrics(self) -> list[Metric]:
        users = None if self.users_unknown else float(len(self.users))
        out = [
            Metric("interactions", float(sum(self.by_type.values())), "count", "activity"),
            Metric("active_users", users, "count", "activity"),
        ]
        out.extend(
            Metric("interactions", float(n), "count", feature)
            for feature, n in sorted(self.by_type.items())
        )
        return out


def _stamp(day: date) -> str:
    return f"{day.isoformat()}T00:00:00Z"


def _fold(out: ActivityDay, activity: Activity, pseudonymize: Pseudonymizer) -> None:
    if activity.id in out.seen:
        return  # ties in created_at can repeat across pages
    out.seen.add(activity.id)
    out.by_type[feature_of(activity.type, prefix=_PREFIX)] += 1
    actor = activity.actor
    if actor is not None and actor.type == "user_actor":
        if actor.user_id:
            out.users.add(pseudonymize(actor.user_id))
        else:
            out.users_unknown = True


async def read_day(
    http: httpx.AsyncClient,
    key: SecretValue,
    budget: Budget,
    day: date,
    pseudonymize: Pseudonymizer,
) -> ActivityDay:
    out = ActivityDay()
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        params = [
            ("created_at.gte", _stamp(day)),
            ("created_at.lt", _stamp(day + timedelta(days=1))),
            ("limit", str(PAGE_SIZE)),
        ]
        if cursor is not None:
            params.append(("after_id", cursor))
        reply = await get_json(http, COMPLIANCE_ACTIVITIES_PATH, params, budget, key)
        if not reply.ok or reply.document is None:
            return ActivityDay(reason=reply.reason)
        try:
            page = ActivityPage.model_validate(reply.document)
            activities = [Activity.model_validate(raw) for raw in page.data]
        except ValidationError:
            return ActivityDay(reason=UNREADABLE)
        for activity in activities:
            if utc_day(activity.created_at) != day:
                return ActivityDay(reason=UNREADABLE)
            _fold(out, activity, pseudonymize)
        if not page.has_more:
            out.seen.clear()
            return out
        if not page.last_id:
            return ActivityDay(reason=UNREADABLE)
        cursor = page.last_id
    return ActivityDay(reason=TRUNCATED)
