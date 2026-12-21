"""ISO weeks and the week-bound user digest (PRP-134 item 3).

``week_digest(customer, week, principal)`` is ``sha256`` over ``customer|ISO week|principal id``
(with an optional deployment salt in front). The week is part of the input, so the digest of one
person differs every week and one person cannot be followed across weeks. The digest is only ever
used as a document id to count distinct active users: no route, export or log returns it.

``NS_METRICS_DIGEST_SALT`` (optional, an operator-held value) is mixed in when set, so a digest
cannot be recomputed by someone who only knows a principal id and a customer id. Without it the
digest is the plain formula the PRP decided; the pseudonymous principal id is then the only
secret. The salt is never logged or stored.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from typing import Final

__all__ = [
    "full_weeks_before",
    "iso_week",
    "week_bounds",
    "week_digest",
]

_SEP: Final = "|"


def iso_week(moment: datetime | date) -> str:
    """``YYYY-Www`` by ISO 8601 week-numbering year (``2026-12-31`` is ``2026-W53``)."""
    year, week, _ = moment.isocalendar()
    return f"{year:04d}-W{week:02d}"


def week_bounds(week: str) -> tuple[datetime, datetime]:
    """Half-open UTC ``[Monday 00:00, next Monday 00:00)`` of an ``iso_week`` label."""
    year_text, week_text = week.split("-W")
    monday = date.fromisocalendar(int(year_text), int(week_text), 1)
    start = datetime(monday.year, monday.month, monday.day, tzinfo=UTC)
    return start, start + timedelta(days=7)


def full_weeks_before(now: datetime, count: int) -> list[str]:
    """The ``count`` most recent COMPLETE ISO weeks before ``now``, newest first.

    The week ``now`` falls in is never included: a growing partial week would let a reader see
    one person arrive by comparing two reads.
    """
    current_monday = (now.astimezone(UTC).date()) - timedelta(days=now.astimezone(UTC).weekday())
    return [iso_week(current_monday - timedelta(days=7 * (i + 1))) for i in range(count)]


def week_digest(customer_id: str, week: str, principal_id: str, *, salt: str = "") -> str:
    parts = (customer_id, week, principal_id)
    text = _SEP.join(parts if not salt else (salt, *parts))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
