"""The per-identity ledger of entitlement edges the projection wrote (PRP-118).

The runner's binding gives the projection guarded sinks and a read view of ENTITIES only, so the
projection keeps its own record of which ``entitled_to`` edges it wrote for an identity, and when
each was first seen, in that identity's scalar ``attributes`` (contract: scalar values, 1024
characters each, 64 keys). Each entry is ``<kind code><24-hex edge slug>.<base36 first seen>``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

__all__ = [
    "KIND_CODES",
    "LEDGER_CAPACITY",
    "LEDGER_KEYS",
    "LedgerEntry",
    "decode_ledger",
    "encode_ledger",
]

KIND_CODES: Final = {
    "azure_role_assignment": "a",
    "app_role_assignment": "p",
    "delegated_permission_grant": "g",
    "directory_role": "d",
}
_KINDS_BY_CODE: Final = {code: kind for kind, code in KIND_CODES.items()}
LEDGER_KEYS: Final = tuple(f"entitlement_ledger_{i:02d}" for i in range(16))
_MAX_VALUE: Final = 1024
_ENTRY: Final = 1 + 24 + 1 + 7 + 1  # code, slug, dot, base36 seconds (7 chars to 2050+), space
LEDGER_CAPACITY: Final = len(LEDGER_KEYS) * (_MAX_VALUE // _ENTRY)
_HEX: Final = frozenset("0123456789abcdef")


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    grant_kind: str
    first_seen: datetime


def _b36(value: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while True:
        value, rem = divmod(value, 36)
        out = digits[rem] + out
        if value == 0:
            return out


def decode_ledger(attributes: Mapping[str, object]) -> dict[str, LedgerEntry]:
    """Slug -> entry. A malformed entry is dropped (it can only cause a missed end date)."""
    out: dict[str, LedgerEntry] = {}
    for key in LEDGER_KEYS:
        raw = attributes.get(key)
        if not isinstance(raw, str):
            continue
        for token in raw.split():
            code, rest = token[:1], token[1:]
            slug, _, stamp = rest.partition(".")
            kind = _KINDS_BY_CODE.get(code)
            if kind is None or len(slug) != 24 or not set(slug) <= _HEX:
                continue
            try:
                seconds = int(stamp, 36)
            except ValueError:
                continue
            out[slug] = LedgerEntry(kind, datetime.fromtimestamp(seconds, tz=UTC))
    return out


def encode_ledger(entries: Mapping[str, LedgerEntry]) -> dict[str, str | None]:
    """Attribute keys for ``entries`` (unused keys set to None, which removes them).

    Raises ``ValueError`` over ``LEDGER_CAPACITY``; the caller caps first.
    """
    if len(entries) > LEDGER_CAPACITY:
        raise ValueError("ledger over capacity")
    tokens = [
        f"{KIND_CODES[e.grant_kind]}{slug}.{_b36(int(e.first_seen.timestamp()))}"
        for slug, e in sorted(entries.items())
    ]
    per_key = _MAX_VALUE // _ENTRY
    out: dict[str, str | None] = {}
    for index, key in enumerate(LEDGER_KEYS):
        chunk = tokens[index * per_key : (index + 1) * per_key]
        out[key] = " ".join(chunk) if chunk else None
    return out
