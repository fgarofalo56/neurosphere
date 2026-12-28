"""In-memory twins of the estate stores (PRP-117). Single event loop, no I/O."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_core.admin.estate.models import ConnectorLease, ConnectorStatus
from neurosphere_core.admin.estate.repository import (
    ConnectorLeaseStore,
    ConnectorStatusRepository,
    LeaseLostError,
    UsageReportRepository,
    bump_etag,
    clamp_limit,
    fence_of,
    new_etag,
    period_stamp,
)

__all__ = [
    "InMemoryConnectorLeaseStore",
    "InMemoryConnectorStatusRepository",
    "InMemoryUsageReportRepository",
]


def _collected(report: UsageReport) -> datetime:
    return datetime.fromisoformat(report.collected_at.root.replace("Z", "+00:00"))


def _same(stored: ConnectorLease, lease: ConnectorLease) -> bool:
    return stored.holder == lease.holder and fence_of(stored.etag) == fence_of(lease.etag)


class InMemoryConnectorLeaseStore(ConnectorLeaseStore):
    def __init__(self) -> None:
        self._docs: dict[tuple[str, str], ConnectorLease] = {}
        self._counter = 0

    def _fence(self) -> str:
        self._counter += 1
        return f"f{self._counter}"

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
            etag=new_etag(self._fence()),
        )
        self._docs[key] = lease
        return lease

    async def renew(
        self, lease: ConnectorLease, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease:
        if not await self.holds(lease, now=now):
            raise LeaseLostError
        key = (lease.customer_id, lease.config_id)
        current = self._docs[key]
        renewed = current.model_copy(
            update={"expires_at": now + ttl, "etag": bump_etag(current.etag)}
        )
        self._docs[key] = renewed
        return renewed

    async def release(self, lease: ConnectorLease, *, now: datetime) -> None:
        key = (lease.customer_id, lease.config_id)
        current = self._docs.get(key)
        if current is not None and _same(current, lease):
            # Keep the document (next generation) but expire it, as the Cosmos class does.
            self._docs[key] = current.model_copy(
                update={"expires_at": now, "etag": bump_etag(current.etag)}
            )

    async def holds(self, lease: ConnectorLease, *, now: datetime) -> bool:
        current = self._docs.get((lease.customer_id, lease.config_id))
        return current is not None and _same(current, lease) and current.expires_at > now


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
        return rows[: clamp_limit(limit)]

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

    async def list(
        self,
        customer_id: str,
        *,
        limit: int = 200,
        report_id_prefix: str | None = None,
        period_from: datetime | None = None,
    ) -> Sequence[UsageReport]:
        since = None if period_from is None else period_stamp(period_from)
        rows = sorted(
            (
                r
                for (c, _), r in self._docs.items()
                if c == customer_id
                and r.report_id.root.startswith(report_id_prefix or "")
                and (since is None or r.period_start.root >= since)
            ),
            key=lambda r: r.report_id.root,
        )
        return rows[: clamp_limit(limit)]
