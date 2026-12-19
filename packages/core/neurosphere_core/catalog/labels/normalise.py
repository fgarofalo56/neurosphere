"""Asset reference normalisation for label matching (PRP-120 clarification 7).

Matching is by resource reference only, never by display name. Both sides (a customer catalog's
asset identifier and a ``GroundingSource.resource_ref``) go through this one function, so a
trailing slash or the case of a scheme or host never splits one asset in two. A reference that
could carry a credential (a query string, user information, a control character) is refused
(``None``): such a reference is never matched and never stored.

``system`` selects the rule set. Every system uses the default rule today; PRP-121 adds the Unity
Catalog rule by registering it in ``SYSTEM_RULES`` without touching the callers.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Final
from urllib.parse import urlsplit

__all__ = ["MAX_REF_LENGTH", "SYSTEM_RULES", "normalise_asset_ref"]

MAX_REF_LENGTH: Final = 1024


def _has_control(value: str) -> bool:
    return any(ord(c) < 0x20 or ord(c) == 0x7F for c in value)


def _default_rule(ref: str) -> str | None:
    if "?" in ref or "#" in ref or _has_control(ref):
        return None
    if "://" in ref:
        parts = urlsplit(ref)
        if not parts.scheme or not parts.hostname or "@" in parts.netloc:
            return None
        port = f":{parts.port}" if parts.port else ""
        path = parts.path.rstrip("/")
        return f"{parts.scheme.lower()}://{parts.hostname.lower()}{port}{path}"
    if ref.startswith("/"):
        # An Azure resource id: ARM treats it case-insensitively.
        return ref.rstrip("/").lower() or None
    return ref.rstrip("/") or None


#: system -> rule. A rule returns the normalised reference or ``None`` (refused).
SYSTEM_RULES: Final[Mapping[str, Callable[[str], str | None]]] = {
    "purview": _default_rule,
    "unity_catalog": _default_rule,
    "manual": _default_rule,
}


def normalise_asset_ref(system: str, ref: str | None) -> str | None:
    """The comparable form of ``ref`` for ``system``, or ``None`` when it must not be matched."""
    if ref is None:
        return None
    text = ref.strip()
    if not text or len(text) > MAX_REF_LENGTH:
        return None
    try:
        return SYSTEM_RULES.get(system, _default_rule)(text)
    except ValueError:  # urlsplit refuses a malformed host or port
        return None
