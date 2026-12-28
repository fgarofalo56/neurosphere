"""Redaction of secrets and sensitive fields before anything reaches a log sink."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from typing import Any, Final

from neurosphere_core.classification import text_rules

REDACTED: Final = "[REDACTED]"

# Field names whose values are never logged (compared case-insensitively).
_SENSITIVE_KEYS: Final = frozenset(
    {"prompt", "response", "password", "authorization", "proxy-authorization"}
)

_AUTH_HEADER = re.compile(r"""(?i)(\bauthorization["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\r\n,;]+)""")
_SAS_SIG = re.compile(r"""(?i)\b(sig=)[^&\s"']+""")
_CONN_KEY = re.compile(r"""(?i)\b(AccountKey|SharedAccessKey|Password|Pwd)(=)[^;\s"']+""")
_SENSITIVE_FIELD = re.compile(
    r"""(?i)\b(prompt|response|password)(["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;&]+)"""
)
#: Detectors not used on log text: credential phrasing matches ordinary diagnostics ("the
#: password is required", "token -> refresh"). The rules above cover the named fields.
_NOT_FOR_LOGS: Final = frozenset({"password_assignment"})

# Attributes every LogRecord carries; anything else came from `extra=`.
STANDARD_ATTRS: Final = frozenset(
    logging.LogRecord("n", 0, "", 0, "", (), None).__dict__.keys() | {"message", "asctime"}
)


def mask_named_fields(text: str) -> str:
    """Replace header values, bearer tokens, SAS signatures and connection-string secrets."""
    text = _AUTH_HEADER.sub(lambda m: m.group(1) + REDACTED, text)
    text = text_rules.BEARER_TOKEN.sub(f"Bearer {REDACTED}", text)
    text = _SAS_SIG.sub(lambda m: m.group(1) + REDACTED, text)
    text = _CONN_KEY.sub(lambda m: m.group(1) + m.group(2) + REDACTED, text)
    return _SENSITIVE_FIELD.sub(lambda m: m.group(1) + m.group(2) + REDACTED, text)


def mask_credentials(text: str) -> str:
    """Replace what the shared credential detectors find: keys, JWTs, URLs with userinfo."""
    found = text_rules.credential_spans(text, exclude=_NOT_FOR_LOGS)
    return text_rules.replace_spans(text, ((s, e) for s, e, _ in found), REDACTED)


def redact_text(text: str) -> str:
    """Both rules above: named fields first, so their labels stay readable."""
    return mask_credentials(mask_named_fields(text))


def redact_value(
    value: Any, *, key: str | None = None, text_rule: Callable[[str], str] = redact_text
) -> Any:
    """Redact recursively; a sensitive key hides its whole value regardless of type."""
    if key is not None and key.lower() in _SENSITIVE_KEYS:
        return REDACTED
    if isinstance(value, str):
        return text_rule(value)
    if isinstance(value, Mapping):
        return {str(k): redact_value(v, key=str(k), text_rule=text_rule) for k, v in value.items()}  # pyright: ignore
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact_value(v, text_rule=text_rule) for v in value]  # pyright: ignore
    return value


class RedactionFilter(logging.Filter):
    """Rewrites the record in place (message, args and extras) so no handler sees originals."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        safe_args: Any
        if isinstance(args, Mapping):
            safe_args = {k: redact_value(v, key=str(k)) for k, v in args.items()}  # pyright: ignore
        elif args:
            safe_args = tuple(redact_value(a) for a in args)
        else:
            safe_args = ()
        try:
            message = str(record.msg) % safe_args if safe_args else str(record.msg)
        except (TypeError, ValueError, KeyError):
            message = f"{record.msg} {safe_args!r}"
        record.msg = redact_text(message)
        record.args = ()
        for name in tuple(record.__dict__):
            if name not in STANDARD_ATTRS:
                record.__dict__[name] = redact_value(record.__dict__[name], key=name)
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        return True
