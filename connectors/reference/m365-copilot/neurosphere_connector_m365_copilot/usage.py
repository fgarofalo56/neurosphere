"""Usage and adoption aggregates from the Graph v1.0 Copilot usage report (verification file).

The report is a per-user CSV. Only the columns listed under "Fields used" are read (the concealed
user principal name and display name columns are never read) and only counts leave this module.
Unknown is None, never 0.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Final

__all__ = ["APP_COLUMNS", "UsageSnapshot", "parse_usage_csv"]

_REFRESH: Final = "report refresh date"
_LAST_ACTIVITY: Final = "last activity date"
_PERIOD: Final = "report period"
_PROMPTS: Final = "prompts submitted for all apps"
#: Documented per-app last-activity columns -> feature token.
APP_COLUMNS: Final[Mapping[str, str]] = {
    "copilot chat last activity date": "copilot-chat",
    "microsoft teams copilot last activity date": "teams",
    "word copilot last activity date": "word",
    "excel copilot last activity date": "excel",
    "powerpoint copilot last activity date": "powerpoint",
    "outlook copilot last activity date": "outlook",
    "onenote copilot last activity date": "onenote",
    "loop copilot last activity date": "loop",
}
MAX_ROWS: Final = 500_000


@dataclass(frozen=True, slots=True)
class UsageSnapshot:
    refresh: date
    period_days: int
    active_users: int
    per_app: Mapping[str, int]
    interactions: float | None


def _day(cell: str | None) -> date | None:
    try:
        return date.fromisoformat((cell or "").strip()[:10])
    except ValueError:
        return None


def parse_usage_csv(content: bytes, period_days: int) -> UsageSnapshot | None:
    """Aggregates of one report, or None when it is unreadable, empty or for another period."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    reader = csv.DictReader(io.StringIO(text))
    fields = {(name or "").strip().lower(): name for name in reader.fieldnames or []}
    if _REFRESH not in fields or _LAST_ACTIVITY not in fields:
        return None
    apps = {col: tok for col, tok in APP_COLUMNS.items() if col in fields}
    refresh: date | None = None
    active = 0
    per_app = dict.fromkeys(apps.values(), 0)
    prompts: float | None = None
    for index, row in enumerate(reader):
        if index >= MAX_ROWS:
            return None
        day = _day(row.get(fields[_REFRESH]))
        if day is None:
            return None
        refresh = refresh or day
        if _PERIOD in fields and (row.get(fields[_PERIOD]) or "").strip() != str(period_days):
            return None
        floor = day - timedelta(days=period_days)
        last = _day(row.get(fields[_LAST_ACTIVITY]))
        active += last is not None and floor <= last <= day
        for col, token in apps.items():
            seen = _day(row.get(fields[col]))
            per_app[token] += seen is not None and floor <= seen <= day
        if _PROMPTS in fields:
            try:
                value = float((row.get(fields[_PROMPTS]) or "").strip())
            except ValueError:
                continue
            if value >= 0:
                prompts = (prompts or 0.0) + value
    if refresh is None:
        return None
    return UsageSnapshot(refresh, period_days, active, per_app, prompts)
