"""The value rules of the four redaction rule sets as they were before issue 408.

Copied from ``copilot/models/redaction.py``, ``observability/redaction.py``,
``audit/content_guard.py`` (and the two extra patterns of ``audit/siem.py``) and
``neurosphere_api/copilot/redaction.py`` at 560dc0e9, for comparison tests only. Never edit a
pattern here: the copy is the baseline that shows the shared rules redact at least as much.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Final

__all__ = [
    "LINEAR_SUSPECTS",
    "audit_findings",
    "copilot_redact",
    "log_redact",
    "siem_scrub",
    "store_redact",
]

REDACTED: Final = "[REDACTED]"

_COPILOT_RULES: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"
        ),
        "[private-key]",
    ),
    (re.compile(r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*)?"), "[token]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "[token]"),
    # Credential phrasing: keep the label, mask the value. Explicit labels also accept "is".
    (
        re.compile(
            r"(?i)\b(account[-_]?key|shared[-_]?access[-_]?key|sharedaccesssignature|sig"
            r"|password|passwd|pwd|passcode|pin|api[-_ ]?key|client[-_ ]?secret|secret)"
            r"([\"']?(?:\s*[=:]\s*|\s+is\s+))(?![\[\s])(\"[^\"]*\"|'[^']*'|\S+)"
        ),
        r"\1\2[credential]",
    ),
    (re.compile(r"(?i)\b(passcode)(\s+)(?![\[\s]|is\b)(\S+)"), r"\1\2[credential]"),
    # Generic key=value / key: value where the key names a secret ("max_tokens" is not one).
    (
        re.compile(
            r"(?i)\b([A-Za-z0-9_.-]*(?:token|secret|password|apikey|api_key)"
            r"(?![_.-]?(?:count|limit|usage|budget|used|total|max|min)\b)"
            r"(?:[_.-][A-Za-z0-9_.-]*)?[\"']?\s*[=:]\s*)(?![\[\s])(\"[^\"]*\"|'[^']*'|\S+)"
        ),
        r"\1[credential]",
    ),
    (re.compile(r"\b(?:sk|pk|ghp|gho|xox[bap])[-_][A-Za-z0-9_-]{16,}\b"), "[credential]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[credential]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
    (re.compile(r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "[id]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[ssn]"),
    # Phones: E.164 needs a leading "+", US formats need separators, so dates (2025-04-14),
    # versions (1.1.0), SSNs (3-2-4) and plain counts never match. Runs before the card rule.
    (re.compile(r"(?<![\w+])\+\d{8,15}\b"), "[phone]"),
    (
        re.compile(r"(?<![\w.-])(?:\+1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}\b"),
        "[phone]",
    ),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[card]"),
    (
        re.compile(
            r"(?i)\b\d{1,6}\s+(?:(?:[a-z][a-z'.-]*|\d+(?:st|nd|rd|th))\s+){1,4}?"
            r"(?:st|street|ave|avenue|rd|road|blvd|boulevard|ln|lane|dr|drive|ct|court|way"
            r"|pl|place|pkwy|hwy)\b\.?"
        ),
        "[address]",
    ),
    # Long opaque runs (hex / base64-ish key material).
    (re.compile(r"\b[A-Za-z0-9+/_-]{40,}={0,2}"), "[credential]"),
)

_LOG_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_LOG_AUTH_HEADER = re.compile(
    r"""(?i)(\bauthorization["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\r\n,;]+)"""
)
_LOG_SAS_SIG = re.compile(r"""(?i)\b(sig=)[^&\s"']+""")
_LOG_CONN_KEY = re.compile(r"""(?i)\b(AccountKey|SharedAccessKey|Password|Pwd)(=)[^;\s"']+""")
_LOG_SENSITIVE_FIELD = re.compile(
    r"""(?i)\b(prompt|response|password)(["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;&]+)"""
)

_AUDIT_JWT: Final = re.compile(r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.?")
_AUDIT_BEARER: Final = re.compile(r"(?i)\bbearer\s+\S")
_AUDIT_EMAIL: Final = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_AUDIT_CONN_SECRET: Final = re.compile(r"(?i)\b(accountkey|sharedaccesskey|password|pwd|sig)=")
_AUDIT_PEM: Final = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_AUDIT_GUID: Final = re.compile(r"(?i)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

_SIEM_JWT: Final = re.compile(r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*)?")
_SIEM_EMAIL: Final = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

_STORE_EMAIL: Final = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_STORE_PERSON_ID: Final = re.compile(
    r"\b(?:commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:person:[a-z0-9._/=-]+", re.IGNORECASE
)


def copilot_redact(text: str) -> str:
    for pattern, marker in _COPILOT_RULES:
        text = pattern.sub(marker, text)
    return text


def log_redact(text: str) -> str:
    text = _LOG_AUTH_HEADER.sub(lambda m: m.group(1) + REDACTED, text)
    text = _LOG_BEARER.sub(f"Bearer {REDACTED}", text)
    text = _LOG_SAS_SIG.sub(lambda m: m.group(1) + REDACTED, text)
    text = _LOG_CONN_KEY.sub(lambda m: m.group(1) + m.group(2) + REDACTED, text)
    return _LOG_SENSITIVE_FIELD.sub(lambda m: m.group(1) + m.group(2) + REDACTED, text)


def audit_findings(text: str) -> list[str]:
    """Categories for a string at an ordinary pointer (no GUID or detail special case)."""
    rules = (
        ("jwt", _AUDIT_JWT),
        ("bearer_token", _AUDIT_BEARER),
        ("email_or_upn", _AUDIT_EMAIL),
        ("credential", _AUDIT_CONN_SECRET),
        ("private_key", _AUDIT_PEM),
        ("raw_object_id", _AUDIT_GUID),
    )
    return [name for name, pattern in rules if pattern.search(text)]


def siem_scrub(text: str) -> str:
    text = _SIEM_JWT.sub(REDACTED, text)
    text = _SIEM_EMAIL.sub(REDACTED, text)
    return _AUDIT_GUID.sub(REDACTED, text)


def _pseudonym(value: str, key: bytes | None) -> str:
    if key is None:
        return "[person]"
    digest = hmac.new(key, value.lower().encode(), hashlib.sha256).hexdigest()
    return f"person-{digest[:10]}"


def store_redact(text: str, *, key: bytes | None) -> str:
    text = _STORE_EMAIL.sub(lambda m: _pseudonym(m.group(0), key), text)
    text = _STORE_PERSON_ID.sub(lambda m: _pseudonym(m.group(0), key), text)
    return copilot_redact(text)


#: The rules with a super-linear worst case, for the timing table.
LINEAR_SUSPECTS: Final = {
    "copilot jwt": _COPILOT_RULES[1][0],
    "copilot key=value": _COPILOT_RULES[5][0],
    "copilot email": _COPILOT_RULES[8][0],
    "audit jwt": _AUDIT_JWT,
    "audit email": _AUDIT_EMAIL,
    "siem jwt": _SIEM_JWT,
    "siem email": _SIEM_EMAIL,
    "store email": _STORE_EMAIL,
}
