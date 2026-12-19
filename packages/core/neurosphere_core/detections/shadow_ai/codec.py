"""Wire format between the ``entra_shadow_ai`` connector and the shadow-AI identity rule.

The connector (PRP-126) writes one ``UsageReport`` per known application and UTC day into the
``estate_usage`` container; the rule reads them back. Both sides use only this module, so the
encoding has one owner:

* ``report_id`` is ``esa-<app key>-<yyyymmdd>`` (the app key is the known-list key, the date the
  UTC day the sign-ins belong to);
* ``source_system`` is ``other`` (PRP-110 lists no dedicated value for identity data);
* every metric carries the feature ``app-<application id>`` (lowercase GUID);
* metrics: ``active_users`` (distinct users that day), ``sign_ins``, ``consent_grants_admin`` and
  ``consent_grants_user`` (a snapshot of the grants at collection time).

Null means not collected, never 0. When ``active_users`` carries ``suppressed_below`` the day had
between 1 and that many users minus one: ``sign_ins`` is then withheld too (null), so a small
group is reported only as "fewer than N". The same holds for ``consent_grants_user``.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Final

__all__ = [
    "APP_KEY",
    "FEATURE_PREFIX",
    "METRIC_CONSENT_ADMIN",
    "METRIC_CONSENT_USER",
    "METRIC_SIGN_INS",
    "METRIC_USERS",
    "REPORT_PREFIX",
    "SOURCE_SYSTEM",
    "app_id_of",
    "feature_for",
    "normalise_app_id",
    "parse_report_id",
    "report_id",
]

REPORT_PREFIX: Final = "esa-"
SOURCE_SYSTEM: Final = "other"
FEATURE_PREFIX: Final = "app-"
METRIC_USERS: Final = "active_users"
METRIC_SIGN_INS: Final = "sign_ins"
METRIC_CONSENT_ADMIN: Final = "consent_grants_admin"
METRIC_CONSENT_USER: Final = "consent_grants_user"

#: Known-list key: lowercase, digits, dot and hyphen (catalog natural keys refuse ``_``).
APP_KEY: Final = re.compile(r"^[a-z0-9][a-z0-9.-]{0,39}$")
_GUID: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_DAY: Final = re.compile(r"^[0-9]{8}$")


def normalise_app_id(raw: object) -> str | None:
    """The lowercase application id when ``raw`` is GUID-shaped, else None."""
    if not isinstance(raw, str):
        return None
    lowered = raw.strip().lower()
    return lowered if _GUID.fullmatch(lowered) else None


def report_id(key: str, day: date) -> str:
    if not APP_KEY.fullmatch(key):
        raise ValueError("invalid app key")
    return f"{REPORT_PREFIX}{key}-{day:%Y%m%d}"


def parse_report_id(value: str) -> tuple[str, date] | None:
    """``(app key, day)`` of a shadow-AI report id, or None for any other report."""
    if not value.startswith(REPORT_PREFIX):
        return None
    key, sep, day = value[len(REPORT_PREFIX) :].rpartition("-")
    if not sep or not APP_KEY.fullmatch(key) or not _DAY.fullmatch(day):
        return None
    try:
        return key, datetime.strptime(day, "%Y%m%d").date()
    except ValueError:
        return None


def feature_for(app_id: str) -> str:
    normal = normalise_app_id(app_id)
    if normal is None:
        raise ValueError("invalid application id")
    return f"{FEATURE_PREFIX}{normal}"


def app_id_of(feature: str | None) -> str | None:
    if feature is None or not feature.startswith(FEATURE_PREFIX):
        return None
    return normalise_app_id(feature[len(FEATURE_PREFIX) :])
