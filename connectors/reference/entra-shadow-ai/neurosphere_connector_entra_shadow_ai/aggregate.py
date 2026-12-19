"""In-memory aggregation and the small-cell rule (items 4 and GD-28).

Sign-ins of one UTC day are reduced to, per known application: successful sign-ins and distinct
people (counted from run-keyed hashes that never leave this run). Grants are reduced to admin
grants and user grants with their distinct people. An application with between 1 and
``min_users`` - 1 people is reported only as "fewer than ``min_users``": the count is null with
``suppressed_below`` set and the sign-in count is withheld too.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Final

from neurosphere_core.detections.shadow_ai.codec import (
    METRIC_CONSENT_ADMIN,
    METRIC_CONSENT_USER,
    METRIC_SIGN_INS,
    METRIC_USERS,
    feature_for,
)

from neurosphere_connector_entra_shadow_ai.models import GrantRow, SignInRow

__all__ = [
    "DEFAULT_MIN_USERS",
    "MIN_USERS_FLOOR",
    "AppConsent",
    "AppDay",
    "consent_by_app",
    "metrics_for",
    "sign_ins_by_app",
]

DEFAULT_MIN_USERS: Final = 5
MIN_USERS_FLOOR: Final = 2


@dataclass(slots=True)
class AppDay:
    sign_ins: int = 0
    people: set[str] = field(default_factory=lambda: set())
    #: Sign-ins whose person was not given (counted, but not as a distinct person).
    unattributed: int = 0


@dataclass(slots=True)
class AppConsent:
    admin: int = 0
    user: int = 0
    people: set[str] = field(default_factory=lambda: set())


def sign_ins_by_app(rows: Iterable[SignInRow], known: set[str], day: date) -> dict[str, AppDay]:
    """Successful sign-ins of ``day`` to known applications, by application id."""
    out: dict[str, AppDay] = {}
    for row in rows:
        if row.app_id not in known or row.day != day or not row.succeeded:
            continue
        entry = out.setdefault(row.app_id, AppDay())
        entry.sign_ins += 1
        if row.person_key is None:
            entry.unattributed += 1
        else:
            entry.people.add(row.person_key)
    return out


def consent_by_app(rows: Iterable[GrantRow]) -> AppConsent:
    out = AppConsent()
    for row in rows:
        if row.consent == "admin":
            out.admin += 1
        else:
            out.user += 1
            if row.person_key is not None:
                out.people.add(row.person_key)
    return out


def _metric(name: str, app_id: str, value: int | None, below: int | None = None) -> dict[str, Any]:
    return {
        "metric": name,
        "feature": feature_for(app_id),
        "value": None if value is None else float(value),
        "unit": "count",
        "currency": None,
        "suppressed_below": below,
    }


def _small(people: int, min_users: int) -> bool:
    return 0 < people < min_users


def metrics_for(
    app_id: str,
    day: AppDay | None,
    consent: AppConsent | None,
    *,
    sign_ins_collected: bool,
    min_users: int,
) -> list[dict[str, Any]]:
    """The four metrics of one application and day. Null = not collected, never 0."""
    if not sign_ins_collected:
        users = _metric(METRIC_USERS, app_id, None)
        sign_ins = _metric(METRIC_SIGN_INS, app_id, None)
    elif day is None:
        users = _metric(METRIC_USERS, app_id, 0)
        sign_ins = _metric(METRIC_SIGN_INS, app_id, 0)
    elif _small(len(day.people) or (1 if day.unattributed else 0), min_users):
        users = _metric(METRIC_USERS, app_id, None, min_users)
        sign_ins = _metric(METRIC_SIGN_INS, app_id, None)
    else:
        users = _metric(METRIC_USERS, app_id, len(day.people))
        sign_ins = _metric(METRIC_SIGN_INS, app_id, day.sign_ins)
    if consent is None:
        admin = _metric(METRIC_CONSENT_ADMIN, app_id, None)
        user = _metric(METRIC_CONSENT_USER, app_id, None)
    else:
        admin = _metric(METRIC_CONSENT_ADMIN, app_id, consent.admin)
        user = (
            _metric(METRIC_CONSENT_USER, app_id, None, min_users)
            if _small(len(consent.people) or (1 if consent.user else 0), min_users)
            else _metric(METRIC_CONSENT_USER, app_id, consent.user)
        )
    return [users, sign_ins, admin, user]
