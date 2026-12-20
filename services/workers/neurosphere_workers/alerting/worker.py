"""The ``alerting`` tick (PRP-132 item 3): one :class:`AlertEvaluator` pass per interval.

The evaluator (``neurosphere_core.incidents.evaluator``) does the work: rules of the worker's
customer, their sources, grouping into incidents and ``incident_opened`` through the PRP-107
publisher. This wrapper logs the pass by counts and reason codes and never lets one failing pass
stop the role (the next interval retries; every write is idempotent).

The role ALERTS ONLY: it never imports the action service and never proposes, approves or
executes anything. A static test pins that the package imports nothing from
``neurosphere_core.actions``.
"""

from __future__ import annotations

import logging
from typing import Final

from neurosphere_core.incidents.evaluator import AlertEvaluator, EvaluationReport

__all__ = ["ROLE_NAME", "TICK_FAILED", "AlertingWorker"]

ROLE_NAME: Final = "alerting"
TICK_FAILED: Final = "alerting_pass_failed"
_LOG: Final = logging.getLogger("neurosphere.workers.alerting")


class AlertingWorker:
    def __init__(self, evaluator: AlertEvaluator) -> None:
        self._evaluator = evaluator
        self.last_report: EvaluationReport | None = None
        self.failures = 0

    async def tick(self) -> EvaluationReport | None:
        try:
            report = await self._evaluator.tick()
        except Exception as exc:
            self.failures += 1
            _LOG.warning(
                "alerting pass failed",
                extra={
                    "event": "alerting.pass_failed",
                    "reason": TICK_FAILED,
                    "error": type(exc).__name__,
                },
            )
            return None
        self.last_report = report
        _LOG.info(
            "alerting pass",
            extra={
                "event": "alerting.pass",
                "rules": report.rules,
                "skipped": report.skipped,
                "opened": report.opened,
                "appended": report.appended,
                "cleared": report.cleared,
            },
        )
        return report
