"""The ``attestation`` tick: one :class:`AttestationEngine` pass per interval (PRP-130 item 4).

The engine does the work. This wrapper logs the pass by counts and reason codes and never lets one
failing pass stop the role (the next interval retries; every write is idempotent). A budget
overrun is a reason code in the report, not an exception.
"""

from __future__ import annotations

import logging
from typing import Final

from neurosphere_workers.attestation.engine import AttestationEngine, TickReport

__all__ = ["ROLE_NAME", "TICK_FAILED", "AttestationWorker"]

ROLE_NAME: Final = "attestation"
TICK_FAILED: Final = "attestation_pass_failed"
_LOG: Final = logging.getLogger("neurosphere.workers.attestation")


class AttestationWorker:
    def __init__(self, engine: AttestationEngine) -> None:
        self._engine = engine
        self.last_report: TickReport | None = None
        self.failures = 0

    async def tick(self) -> TickReport | None:
        try:
            report = await self._engine.tick()
        except Exception as exc:
            self.failures += 1
            _LOG.warning(
                "attestation pass failed",
                extra={
                    "event": "attestation.pass_failed",
                    "reason": TICK_FAILED,
                    "error": type(exc).__name__,
                },
            )
            return None
        self.last_report = report
        _LOG.info(
            "attestation pass",
            extra={
                "event": "attestation.pass",
                "materialized": report.materialized,
                "reminders": report.reminders,
                "overdue": report.overdue,
                "escalated": report.escalated,
                "waived": report.waived,
                "stamped": report.stamped,
                "retire_reviews": report.retire_reviews,
                "lost_races": report.lost_races,
                "failures": report.failures,
                "truncated": report.truncated_reason,
            },
        )
        return report
