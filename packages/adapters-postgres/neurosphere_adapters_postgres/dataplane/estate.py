"""The estate stores (PRP-117) on ``connector_status`` and ``estate_usage``.

``connector_status`` holds ``status:<config_id>`` and ``lease:<config_id>`` documents,
``estate_usage`` one report per ``report_id``; both partitioned on ``customer_id``. A status write
locks the lease row and writes the status in ONE transaction (the Cosmos transactional batch). A
usage write checks the lease first and then replaces under the report's etag, as on Cosmos, where
the two are in different containers.
"""

from __future__ import annotations

import builtins
import logging
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import uuid4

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
from neurosphere_core.errors import (
    DependencyTransientError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
    ValidationIssue,
)
from pydantic import ValidationError

from neurosphere_adapters_postgres.collection import (
    ETAG_FIELD,
    Comparison,
    Partition,
    PgCollection,
    PgQuery,
)
from neurosphere_adapters_postgres.dataplane.common import store_errors
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = [
    "PgConnectorLeaseStore",
    "PgConnectorStatusRepository",
    "PgUsageReportRepository",
]

STATUS_CONTAINER: Final = "connector_status"
USAGE_CONTAINER: Final = "estate_usage"
_RETRIES: Final = 3
_FORBIDDEN_ID_CHARS: Final = frozenset("/\\?#")
_STATUS_TYPE: Final = "status"
_LEASE_TYPE: Final = "lease"
_USAGE_TYPE: Final = "usage_report"
_log = logging.getLogger("neurosphere.estate")


def _partition(customer_id: str) -> Partition:
    return {"customer_id": customer_id}


def _unavailable() -> Any:
    return store_errors("estate_store_unavailable", "estate store unavailable")


def _contended() -> DependencyTransientError:
    return DependencyTransientError("estate store contended", reason="estate_store_contended")


def _check_id(value: str) -> str:
    """The id rule of the Cosmos store, so both accept the same configs and reports."""
    if not value or any(ch in _FORBIDDEN_ID_CHARS or ord(ch) < 0x20 for ch in value):
        detail = "identifier is not a legal document id"
        raise InvalidSchemaError(
            detail, errors=[ValidationIssue("/id", detail)], reason="estate_id_invalid"
        )
    return value


def _document(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in (ETAG_FIELD, "id", "doc_type")}


def _lease_body(lease: ConnectorLease) -> dict[str, Any]:
    doc = lease.model_dump(mode="json")
    doc["id"] = lease.doc_id
    doc["doc_type"] = _LEASE_TYPE
    return doc


def _lease_of(row: Mapping[str, Any]) -> ConnectorLease | None:
    try:
        return ConnectorLease.model_validate(_document(row))
    except ValidationError:
        _log.warning("estate lease record invalid", extra={"reason": "estate_record_invalid"})
        return None


def _same(stored: ConnectorLease, lease: ConnectorLease) -> bool:
    return stored.holder == lease.holder and fence_of(stored.etag) == fence_of(lease.etag)


def _held(stored: ConnectorLease, lease: ConnectorLease, now: datetime) -> bool:
    return _same(stored, lease) and stored.expires_at > now


class PgConnectorLeaseStore(ConnectorLeaseStore):
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, STATUS_CONTAINER)

    async def read(
        self, customer_id: str, config_id: str
    ) -> tuple[ConnectorLease | None, str | None]:
        """``(lease, row etag)``; the lease is ``None`` when absent or malformed."""
        with _unavailable():
            row = await self._rows.get(_partition(customer_id), _check_id(f"lease:{config_id}"))
        if row is None:
            return None, None
        return _lease_of(row), str(row[ETAG_FIELD])

    async def _write(self, lease: ConnectorLease, *, etag: str | None) -> bool:
        """Create or replace; ``False`` when another writer got there first."""
        partition = _partition(lease.customer_id)
        try:
            with _unavailable():
                if etag is None:
                    await self._rows.insert(partition, _lease_body(lease))
                else:
                    await self._rows.replace(partition, _lease_body(lease), if_match=etag)
        except (StaleVersionError, NotFoundError):
            return False
        return True

    async def acquire(
        self, customer_id: str, config_id: str, holder: str, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease | None:
        for _ in range(_RETRIES):
            current, etag = await self.read(customer_id, config_id)
            if current is not None and current.expires_at > now and current.holder != holder:
                return None
            lease = ConnectorLease(
                customer_id=customer_id,
                config_id=config_id,
                holder=holder,
                acquired_at=now,
                expires_at=now + ttl,
                etag=new_etag(uuid4().hex),
            )
            if await self._write(lease, etag=etag):
                return lease
        return None  # another replica kept winning the race: not ours

    async def renew(
        self, lease: ConnectorLease, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease:
        for _ in range(_RETRIES):
            current, etag = await self.read(lease.customer_id, lease.config_id)
            if current is None or etag is None or not _held(current, lease, now):
                raise LeaseLostError
            renewed = current.model_copy(
                update={"expires_at": now + ttl, "etag": bump_etag(current.etag)}
            )
            if await self._write(renewed, etag=etag):
                return renewed
        raise _contended()

    async def release(self, lease: ConnectorLease, *, now: datetime) -> None:
        for _ in range(_RETRIES):
            current, etag = await self.read(lease.customer_id, lease.config_id)
            if current is None or etag is None or not _same(current, lease):
                return
            expired = current.model_copy(
                update={"expires_at": min(now, current.expires_at), "etag": bump_etag(current.etag)}
            )
            if await self._write(expired, etag=etag):
                return
        raise _contended()

    async def holds(self, lease: ConnectorLease, *, now: datetime) -> bool:
        current, _ = await self.read(lease.customer_id, lease.config_id)
        return current is not None and _held(current, lease, now)


class PgConnectorStatusRepository(ConnectorStatusRepository):
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, STATUS_CONTAINER, fields=("doc_type", "config_id"))
        self._leases = PgConnectorLeaseStore(db)

    @property
    def leases(self) -> PgConnectorLeaseStore:
        """The lease store over the same table (the fence of :meth:`save`)."""
        return self._leases

    async def get(self, customer_id: str, config_id: str) -> ConnectorStatus | None:
        with _unavailable():
            row = await self._rows.get(_partition(customer_id), _check_id(f"status:{config_id}"))
        if row is None:
            return None
        try:
            return ConnectorStatus.model_validate(_document(row))
        except ValidationError:
            _log.warning("estate status record invalid", extra={"reason": "estate_record_invalid"})
            return None

    async def list(self, customer_id: str, *, limit: int = 200) -> Sequence[ConnectorStatus]:
        query = PgQuery(
            limit=clamp_limit(limit), eq=(("doc_type", _STATUS_TYPE),), order="config_id"
        )
        with _unavailable():
            rows = await self._rows.query(_partition(customer_id), query)
        found: builtins.list[ConnectorStatus] = []
        for row in rows:
            try:
                found.append(ConnectorStatus.model_validate(_document(row)))
            except ValidationError:
                _log.warning(
                    "estate status record skipped", extra={"reason": "estate_record_invalid"}
                )
        return sorted(found, key=lambda s: s.config_id)

    @staticmethod
    def _body(status: ConnectorStatus) -> dict[str, Any]:
        doc = status.model_dump(mode="json")
        doc["id"] = _check_id(status.doc_id)
        doc["doc_type"] = _STATUS_TYPE
        return doc

    async def save(self, status: ConnectorStatus, *, lease: ConnectorLease, now: datetime) -> None:
        if (lease.customer_id, lease.config_id) != (status.customer_id, status.config_id):
            raise LeaseLostError
        body = self._body(status)
        with _unavailable():
            async with self._rows.transaction(_partition(status.customer_id)) as transaction:
                row = await transaction.get_for_update(f"lease:{status.config_id}")
                current = None if row is None else _lease_of(row)
                if current is None or not _held(current, lease, now):
                    raise LeaseLostError
                await transaction.upsert(body)

    async def save_static(self, status: ConnectorStatus) -> bool:
        body = self._body(status)
        partition = _partition(status.customer_id)
        for _ in range(_RETRIES):
            with _unavailable():
                row = await self._rows.get(partition, status.doc_id)
            if row is not None:
                try:
                    stored = ConnectorStatus.model_validate(_document(row))
                except ValidationError:
                    stored = None  # overwriting self-heals
                if stored is not None and stored.model_dump(
                    exclude={"updated_at"}
                ) == status.model_dump(exclude={"updated_at"}):
                    return False
            try:
                with _unavailable():
                    if row is None:
                        await self._rows.insert(partition, body)
                    else:
                        await self._rows.replace(partition, body, if_match=str(row[ETAG_FIELD]))
            except (StaleVersionError, NotFoundError):
                continue
            return True
        raise _contended()


def _collected(report: UsageReport) -> datetime:
    return datetime.fromisoformat(report.collected_at.root.replace("Z", "+00:00"))


class PgUsageReportRepository(UsageReportRepository):
    def __init__(self, db: PgDatabase, leases: ConnectorLeaseStore) -> None:
        self._rows = PgCollection(db, USAGE_CONTAINER, fields=("doc_type", "id", "period_start"))
        self._leases = leases

    async def _read(
        self, customer_id: str, report_id: str
    ) -> tuple[UsageReport | None, str | None]:
        with _unavailable():
            row = await self._rows.get(_partition(customer_id), _check_id(report_id))
        if row is None:
            return None, None
        try:
            return UsageReport.model_validate(_document(row)), str(row[ETAG_FIELD])
        except ValidationError:
            _log.warning("estate usage record invalid", extra={"reason": "estate_record_invalid"})
            return None, str(row[ETAG_FIELD])

    async def put(self, report: UsageReport, *, lease: ConnectorLease, now: datetime) -> bool:
        customer, report_id = report.customer_id.root, _check_id(report.report_id.root)
        if lease.customer_id != customer or not await self._leases.holds(lease, now=now):
            raise LeaseLostError
        body = report.model_dump(mode="json")
        body["id"] = report_id
        body["doc_type"] = _USAGE_TYPE
        for _ in range(_RETRIES):
            current, etag = await self._read(customer, report_id)
            if current is not None and _collected(current) > _collected(report):
                return False
            try:
                with _unavailable():
                    if etag is None:
                        await self._rows.insert(_partition(customer), body)
                    else:
                        await self._rows.replace(_partition(customer), body, if_match=etag)
            except (StaleVersionError, NotFoundError):
                continue  # re-read: the newer-wins comparison runs against the winner
            return True
        raise _contended()

    async def get(self, customer_id: str, report_id: str) -> UsageReport | None:
        return (await self._read(customer_id, report_id))[0]

    async def list(
        self,
        customer_id: str,
        *,
        limit: int = 200,
        report_id_prefix: str | None = None,
        period_from: datetime | None = None,
    ) -> Sequence[UsageReport]:
        compare: builtins.list[tuple[str, Comparison, str]] = []
        if report_id_prefix:
            # A half-open string range is the prefix match, as on Cosmos.
            end = report_id_prefix[:-1] + chr(ord(report_id_prefix[-1]) + 1)
            compare.append(("id", ">=", report_id_prefix))
            compare.append(("id", "<", end))
        if period_from is not None:
            compare.append(("period_start", ">=", period_stamp(period_from)))
        query = PgQuery(
            limit=clamp_limit(limit),
            eq=(("doc_type", _USAGE_TYPE),),
            compare=tuple(compare),
            order="id",
        )
        with _unavailable():
            rows = await self._rows.query(_partition(customer_id), query)
        found: builtins.list[UsageReport] = []
        for row in rows:
            try:
                found.append(UsageReport.model_validate(_document(row)))
            except ValidationError:
                _log.warning(
                    "estate usage record skipped", extra={"reason": "estate_record_invalid"}
                )
        return sorted(found, key=lambda r: r.report_id.root)
