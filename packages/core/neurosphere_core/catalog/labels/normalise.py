"""Asset reference normalisation for label matching (PRP-120 clarification 7).

Matching is by resource reference only, never by display name. Both sides (a customer catalog's
asset identifier and a ``GroundingSource.resource_ref``) go through this one function, so a
trailing slash or the case of a scheme or host never splits one asset in two. A reference that
could carry a credential (a query string, user information, a control character) is refused
(``None``): such a reference is never matched and never stored.

``system`` selects the rule set. ``unity_catalog`` (PRP-121) has its own rule: a Unity table is the
three-level name ``catalog.schema.table``. Unity Catalog stores object names in lowercase; a name
has at most 255 characters and never a period, space, forward slash or control character
(docs/connectors/verification/unity-catalog.md). Surrounding backticks of a part are removed. Any
other form (a URL, a two-part name, a path) is refused for Unity and never matched.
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


_UNITY_PART_MAX: Final = 255
_UNITY_FORBIDDEN: Final = frozenset(" /`")


def _unity_part(part: str) -> str | None:
    if len(part) >= 2 and part.startswith("`") and part.endswith("`"):
        part = part[1:-1]
    if not part or len(part) > _UNITY_PART_MAX or _has_control(part):
        return None
    if any(c in _UNITY_FORBIDDEN for c in part):
        return None
    return part.lower()


def _unity_rule(ref: str) -> str | None:
    """``catalog.schema.table`` lower-cased; ``None`` for any other shape (PRP-121)."""
    parts = ref.split(".")
    if len(parts) != 3:
        return None
    out = [p for p in map(_unity_part, parts) if p is not None]
    return ".".join(out) if len(out) == 3 else None


#: system -> rule. A rule returns the normalised reference or ``None`` (refused).
SYSTEM_RULES: Final[Mapping[str, Callable[[str], str | None]]] = {
    "purview": _default_rule,
    "unity_catalog": _unity_rule,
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
