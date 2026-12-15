"""``CaptureOutcome``: what one ``capture_interaction`` call did. Codes, part names and counts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["CaptureOutcome", "CaptureReason"]


class CaptureReason:
    """Reason codes added by capture. A failed request carries a ``neurosphere_agent.Reason``."""

    CAPTURED: Final = "captured"
    DISABLED: Final = "disabled"
    NOT_CONFIGURED: Final = "sdk_not_configured"
    DOMAIN_NOT_SET: Final = "domain_not_set"
    INVALID_INPUT: Final = "invalid_input"
    NO_POLICY: Final = "no_policy"
    NOTHING_TO_SEND: Final = "nothing_to_send"
    SCOPE_MALFORMED: Final = "scope_malformed"
    REDACTION_FAILED: Final = "redaction_failed"
    EDGE_DROPPED: Final = "edge_dropped"
    EDGE_SHED: Final = "edge_shed"
    EDGE_FAILED: Final = "edge_failed"
    #: The edge accepted the post but did not say what it did with the content.
    RESULT_UNKNOWN: Final = "result_unknown"
    INTERNAL_ERROR: Final = "internal_error"


@dataclass(frozen=True, slots=True)
class CaptureOutcome:
    """Never carries content. ``captured`` is True only when the edge confirmed the capture."""

    captured: bool
    reason: str
    #: Part names put on the wire (empty when no content was sent).
    parts: tuple[str, ...] = ()
    truncated_parts: tuple[str, ...] = ()
    #: Credential values replaced in those parts before sending.
    redacted_credentials: int = 0
    #: HTTP status of the content post, when there was one.
    status: int | None = None
