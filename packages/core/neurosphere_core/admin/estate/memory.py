"""In-memory twins of the estate stores (PRP-117). Single event loop, no I/O."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_core.admin.estate.models import ConnectorLease, ConnectorStatus
from neurosphere_core.admin.estate.repository import (
    MAX_LIST,
    ConnectorLeaseStore,
    ConnectorStatusRepository,
    LeaseLostError,
    UsageReportRepository,
)

__all__ = [
    "InMemoryConnectorLeaseStore",
    "InMemoryConnectorStatusRepository",
    "InMemoryUsageReportRepository",
]


def _collected(report: UsageReport) -> datetime:
    return datetime.fromisoformat(report.collected_at.root.replace("Z", "+00:00"))


def _bounded(limit: int) -> int:
    if limit < 1:
        raise ValueError("limit must be positive")
    return min(limit, MAX_LIST)


class InMemoryConnectorLeaseStore(ConnectorLeaseStore):
    def __init__(self) -> None:
        self._docs: dict[tuple[str, str], ConnectorLease] = {}
        self._counter = 0

    def _etag(self) -> str:
        self._counter += 1
        return f"lease-{self._counter}"

    async def acquire(
        self, customer_id: str, config_id: str, holder: str, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease | None:
        key = (customer_id, config_id)
        current = self._docs.get(key)
        if current is not None and current.expires_at > now and current.holder != holder:
            return None
        lease = ConnectorLease(
            customer_id=customer_id,
            config_id=config_id,
            holder=holder,
            acquired_at=now,
            expires_at=now + ttl,
            etag=self._etag(),
        )
        self._docs[key] = lease
        return lease

    async def renew(
        self, lease: ConnectorLease, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease:
        if not await self.holds(lease, now=now):
            raise LeaseLostError
        renewed = lease.model_copy(update={"expires_at": now + ttl, "etag": self._etag()})
        self._docs[(lease.customer_id, lease.config_id)] = renewed
        return renewed

    async def release(self, lease: ConnectorLease, *, now: datetime) -> None:
        key = (lease.customer_id, lease.config_id)
        current = self._docs.get(key)
        if current is not None and current.etag == lease.etag and current.holder == lease.holder:
            # Keep the document (a fresh etag) but expire it, as the Cosmos twin will.
            self._docs[key] = current.model_copy(update={"expires_at": now, "etag": self._etag()})

    async def holds(self, lease: ConnectorLease, *, now: datetime) -> bool:
        current = self._docs.get((lease.customer_id, lease.config_id))
        return (
            current is not None
            and current.etag == lease.etag
            and current.holder == lease.holder
            and current.expires_at > now
        )


class InMemoryConnectorStatusRepository(ConnectorStatusRepository):
    """``leases`` is the store the fence is checked against (the same one the runner uses)."""

    def __init__(self, leases: ConnectorLeaseStore) -> None:
        self._leases = leases
        self._docs: dict[tuple[str, str], ConnectorStatus] = {}

    async def get(self, customer_id: str, config_id: str) -> ConnectorStatus | None:
        return self._docs.get((customer_id, config_id))

    async def list(self, customer_id: str, *, limit: int = 200) -> Sequence[ConnectorStatus]:
        rows = sorted(
            (s for (c, _), s in self._docs.items() if c == customer_id),
            key=lambda s: s.config_id,
        )
        return rows[: _bounded(limit)]

    async def save(self, status: ConnectorStatus, *, lease: ConnectorLease, now: datetime) -> None:
        if (lease.customer_id, lease.config_id) != (status.customer_id, status.config_id):
            raise LeaseLostError
        if not await self._leases.holds(lease, now=now):
            raise LeaseLostError
        self._docs[(status.customer_id, status.config_id)] = status

    async def save_static(self, status: ConnectorStatus) -> bool:
        key = (status.customer_id, status.config_id)
        current = self._docs.get(key)
        if current is not None and current.model_dump(exclude={"updated_at"}) == status.model_dump(
            exclude={"updated_at"}
        ):
            return False
        self._docs[key] = status
        return True


class InMemoryUsageReportRepository(UsageReportRepository):
    def __init__(self, leases: ConnectorLeaseStore) -> None:
        self._leases = leases
        self._docs: dict[tuple[str, str], UsageReport] = {}

    async def put(self, report: UsageReport, *, lease: ConnectorLease, now: datetime) -> bool:
        if lease.customer_id != report.customer_id.root:
            raise LeaseLostError
        if not await self._leases.holds(lease, now=now):
            raise LeaseLostError
        key = (report.customer_id.root, report.report_id.root)
        current = self._docs.get(key)
        if current is not None and _collected(current) > _collected(report):
            return False
        self._docs[key] = report
        return True

    async def get(self, customer_id: str, report_id: str) -> UsageReport | None:
        return self._docs.get((customer_id, report_id))

    async def list(self, customer_id: str, *, limit: int = 200) -> Sequence[UsageReport]:
        rows = sorted(
            (r for (c, _), r in self._docs.items() if c == customer_id),
            key=lambda r: r.report_id.root,
        )
        return rows[: _bounded(limit)]
