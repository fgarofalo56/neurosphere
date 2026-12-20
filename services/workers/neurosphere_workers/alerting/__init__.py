"""Alerting worker: evaluate alert rules into incidents (PRP-132 item 3)."""

from neurosphere_workers.alerting.worker import ROLE_NAME, AlertingWorker

__all__ = ["ROLE_NAME", "AlertingWorker"]
