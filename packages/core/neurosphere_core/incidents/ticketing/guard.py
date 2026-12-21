"""Fail-closed content and secret guard for a ticket (PRP-133 item 2).

A ticket leaves NeuroSphere for a system the product does not control, so every text that could
carry operator-written or upstream text (the incident title, the alert rule name, link refs) and
the rendered title and body are scanned with PRP-101's detectors before anything is sent: the
credential and secret detectors plus the payment card, IBAN, US SSN and e-mail detectors.

A hit refuses the draft with ``ticket_body_rejected``; the error names the field (a JSON pointer)
and a category code, never the matched text, its offsets or a neighbouring character. A detector
that raises refuses too (``detector_error``): fail closed, never "nothing found".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from neurosphere_core.classification import Detector, secret_detectors
from neurosphere_core.classification.detectors.identifiers import (
    EmailAddressDetector,
    IbanDetector,
    PaymentCardDetector,
    UsSsnDetector,
)
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = ["DETECTOR_ERROR", "TICKET_BODY_REJECTED", "TicketBodyGuard", "TicketBodyRejectedError"]

TICKET_BODY_REJECTED: Final = "ticket_body_rejected"
DETECTOR_ERROR: Final = "detector_error"


class TicketBodyRejectedError(InvalidSchemaError):
    """422 ``ticket_body_rejected``: one issue per refused field, ``<pointer>`` + a code."""

    def __init__(self, issues: Sequence[ValidationIssue]) -> None:
        super().__init__(
            "the ticket would carry sensitive text; nothing was sent",
            errors=list(issues),
            reason=TICKET_BODY_REJECTED,
        )

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(issue.detail for issue in self.errors or ())


def _default_detectors() -> tuple[Detector, ...]:
    return (
        *secret_detectors(),
        PaymentCardDetector(),
        IbanDetector(),
        UsSsnDetector(),
        EmailAddressDetector(),
    )


class TicketBodyGuard:
    """Scans named texts; raises :class:`TicketBodyRejectedError` on any finding."""

    def __init__(self, detectors: Sequence[Detector] | None = None) -> None:
        self._detectors = tuple(detectors) if detectors is not None else _default_detectors()

    def check(self, texts: Mapping[str, str | None]) -> None:
        """``texts`` maps a JSON pointer (``/title``) to the text; ``None`` values are skipped."""
        issues: list[ValidationIssue] = []
        for pointer, text in texts.items():
            if not text:
                continue
            code = self._scan(text)
            if code is not None:
                issues.append(ValidationIssue(pointer, code))
        if issues:
            raise TicketBodyRejectedError(issues)

    def _scan(self, text: str) -> str | None:
        for detector in self._detectors:
            try:
                matches = detector.find(text)
            except Exception:
                return DETECTOR_ERROR
            if matches:
                return f"{matches[0].category}_detected"
        return None
