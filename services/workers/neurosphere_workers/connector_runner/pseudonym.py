"""``Pseudonymizer``: vendor user id to the catalog ``person_id`` form (PRP-117, clarification 9).

HMAC-SHA256 over the vendor id with the per-config salt, rendered as
``<cloud>:<customer>:<source>:person:psn_<32 hex>`` (the catalog ``person`` id grammar). Vendor ids,
UPNs and emails never leave the connector call. With no usable salt the pseudonymizer raises with
reason ``connector_salt_unavailable``: it never falls back to an unsalted or shared hash.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Final

from neurosphere_core.errors import CapabilityUnavailableError

from neurosphere_workers.connector_runner.reasons import SALT_UNAVAILABLE

__all__ = [
    "MIN_SALT_BYTES",
    "HmacPseudonymizer",
    "UnavailablePseudonymizer",
    "salt_from_secret",
]

MIN_SALT_BYTES: Final = 16
_HEX_CHARS: Final = 32


def salt_from_secret(value: str | None) -> bytes | None:
    """The salt bytes, or ``None`` when empty or shorter than :data:`MIN_SALT_BYTES`."""
    if value is None:
        return None
    raw = value.encode("utf-8")
    return raw if len(raw) >= MIN_SALT_BYTES else None


class UnavailablePseudonymizer:
    """Stands in when no salt is configured or readable; every call fails closed."""

    def __call__(self, vendor_user_id: str) -> str:
        raise CapabilityUnavailableError(SALT_UNAVAILABLE)


class HmacPseudonymizer:
    def __init__(self, *, salt: bytes, cloud: str, customer_id: str, source: str) -> None:
        if len(salt) < MIN_SALT_BYTES:
            raise CapabilityUnavailableError(SALT_UNAVAILABLE)
        self._salt = salt
        self._prefix = f"{cloud}:{customer_id}:{source}:person:psn_"

    def __call__(self, vendor_user_id: str) -> str:
        cleaned = vendor_user_id.strip()
        if not cleaned:
            raise ValueError("vendor user id is empty")
        digest = hmac.new(self._salt, cleaned.encode("utf-8"), hashlib.sha256).hexdigest()
        return self._prefix + digest[:_HEX_CHARS]
