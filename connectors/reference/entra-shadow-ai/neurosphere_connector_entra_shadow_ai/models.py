"""Allowlist models: what is kept from a sign-in or a permission grant (item 3).

Person fields are dropped at parse time. ``SignInRow`` and ``GrantRow`` have no field for a user
principal name, display name, email, IP address, location or device; the only person-derived value
is ``person_key``, a keyed hash made with a key that exists for one run only (``RunKey``) and is
never written anywhere. It lets the aggregation count distinct people and is gone when the run
ends: no row, sink, log or status document ever carries it.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final, Literal

from neurosphere_core.detections.shadow_ai.codec import normalise_app_id

__all__ = ["GrantRow", "RunKey", "SignInRow", "parse_grant", "parse_sign_in"]

#: The only sign-in fields read. Everything else in the payload is never looked at.
SIGN_IN_FIELDS: Final = ("appId", "createdDateTime", "status", "userId")
#: The only grant fields read.
GRANT_FIELDS: Final = ("consentType", "principalId")


class RunKey:
    """A random per-run HMAC key. Not persisted, not logged, not reprinted."""

    __slots__ = ("_key",)

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)

    def __repr__(self) -> str:
        return "RunKey(<hidden>)"

    def digest(self, value: str) -> str:
        return hmac.new(self._key, value.encode("utf-8"), hashlib.sha256).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class SignInRow:
    app_id: str
    day: date
    succeeded: bool
    person_key: str | None


@dataclass(frozen=True, slots=True)
class GrantRow:
    consent: Literal["admin", "user"]
    person_key: str | None


def _when(raw: object) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo else None


def parse_sign_in(item: Mapping[str, Any], key: RunKey) -> SignInRow | None:
    """A ``SignInRow`` from one sign-in object, or None when it cannot be attributed."""
    app_id = normalise_app_id(item.get("appId"))
    moment = _when(item.get("createdDateTime"))
    if app_id is None or moment is None:
        return None
    status: Any = item.get("status")
    code = status.get("errorCode") if isinstance(status, Mapping) else None
    user = item.get("userId")
    person = key.digest(user.strip().lower()) if isinstance(user, str) and user.strip() else None
    return SignInRow(app_id, moment.date(), code == 0, person)


def parse_grant(item: Mapping[str, Any], key: RunKey) -> GrantRow | None:
    """``AllPrincipals`` is an admin grant; ``Principal`` a user grant (its principal hashed)."""
    kind = item.get("consentType")
    if kind == "AllPrincipals":
        return GrantRow("admin", None)
    if kind == "Principal":
        principal = item.get("principalId")
        person = key.digest(principal.lower()) if isinstance(principal, str) and principal else None
        return GrantRow("user", person)
    return None
