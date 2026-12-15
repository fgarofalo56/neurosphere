"""Runner-built ``UsageSink`` (PRP-117): revalidated, tenancy checked, fenced and audited.

The generated ``UsageReport`` model drops the schema's ``if/then`` rules and has no uniqueness, so
:func:`validate_usage_report` re-applies them (``usage-report.schema.json``): cost is currency,
tokens are tokens, count and token units carry no currency, a currency figure carries one, a
suppressed figure has a null value, the domain is on the report's cloud, the period is ordered and
a ``(metric, feature)`` pair appears once.
"""

from __future__ import annotations

from datetime import datetime

from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.admin.estate import UsageReportRepository
from neurosphere_core.errors import InvalidSchemaError
from pydantic import ValidationError

from neurosphere_workers.connector_runner.audit import EstateAuditor
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

__all__ = ["USAGE_INVALID", "RunnerUsageSink", "validate_usage_report"]

USAGE_INVALID = "usage_report_invalid"


def _invalid() -> InvalidSchemaError:
    return InvalidSchemaError("the usage report is not valid", reason=USAGE_INVALID)


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate_usage_report(report: UsageReport) -> UsageReport:
    """Re-validate from the dumped JSON (a ``model_construct`` bypass fails) and apply the rules."""
    try:
        checked = UsageReport.model_validate(report.model_dump(mode="json"))
    except ValidationError:
        raise _invalid() from None
    if not checked.domain_id.root.startswith(f"{checked.cloud.root}:"):
        raise _invalid()
    if _ts(checked.period_end.root) < _ts(checked.period_start.root):
        raise _invalid()
    seen: set[tuple[str, str | None]] = set()
    for metric in checked.metrics:
        key = (metric.metric, metric.feature)
        if key in seen:
            raise _invalid()
        seen.add(key)
        if metric.metric == "cost" and metric.unit != "currency":
            raise _invalid()
        if metric.metric == "tokens" and metric.unit != "tokens":
            raise _invalid()
        if metric.unit in ("count", "tokens") and metric.currency is not None:
            raise _invalid()
        if metric.unit == "currency" and metric.value is not None and metric.currency is None:
            raise _invalid()
        if metric.suppressed_below is not None and metric.value is not None:
            raise _invalid()
    return checked


class RunnerUsageSink:
    def __init__(
        self,
        *,
        repository: UsageReportRepository,
        guard: TenancyGuard,
        handle: LeaseHandle,
        auditor: EstateAuditor,
        connector_kind: str,
    ) -> None:
        self._repository = repository
        self._guard = guard
        self._handle = handle
        self._auditor = auditor
        self._kind = connector_kind
        self.emitted = 0

    async def emit(self, report: UsageReport) -> None:
        checked = validate_usage_report(report)
        self._guard.check_customer_cloud(checked.customer_id.root, checked.cloud.root)
        self._guard.check_domain(checked.domain_id.root)
        self._guard.check_connector(checked.connector_id.root)
        self._handle.ensure()

        async def write() -> None:
            self._handle.ensure()
            await self._repository.put(checked, lease=self._handle.lease, now=self._handle.now)

        canonical = (
            f"{self._guard.cloud}:{self._guard.customer_id}:{self._kind}:"
            f"usage_report:{checked.report_id.root}"
        )
        await self._auditor.mutate(
            operation="estate.usage_report.put",
            domain_id=checked.domain_id.root,
            canonical_id=canonical,
            entity_type="usage_report",
            mutate=write,
            detail="estate.usage_report.put",
        )
        self.emitted += 1
