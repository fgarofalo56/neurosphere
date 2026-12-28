"""Cosmos NoSQL classes of the estate stores (PRP-117 item 4; azure-cosmos aio).

This is the ONLY module of ``neurosphere_core.admin.estate`` that imports ``azure``; the package
``__init__`` never imports it, so protocol users stay vendor-free. Containers (both partitioned by
``/customer_id``, no TTL, declared in ``neurosphere_core.stores.containers``):

* ``connector_status``: two document types, ``status:<config_id>`` and ``lease:<config_id>``;
* ``estate_usage``: one aggregate usage report per ``report_id``.

Lease. ``acquire`` is create-if-absent or an ETag-conditional replace, so two racing replicas
cannot both take it; expiry is judged on the caller's ``now``. ``release`` expires the document
and keeps it. The lease document carries the logical ``etag`` (``<fence>.<generation>``, see
:mod:`neurosphere_core.admin.estate.repository`); Cosmos' own ``_etag`` is only the optimistic
concurrency token of one read-then-write and is never handed to a caller.

Status. ``save`` is ONE transactional batch in ``connector_status``: a conditional replace of the
UNCHANGED lease document (``if_match`` the ``_etag`` read a moment ago, after checking holder,
fence and expiry on the caller's ``now``) plus the status upsert. If the lease moved in between,
the replace fails with 412 and the whole batch is rolled back; the write is retried a bounded
number of times from a fresh read, and a lease that is no longer held ends in ``LeaseLostError``.
The replace changes the lease document's physical ``_etag`` but not its fence, so the holder's
next ``renew``, ``release`` or ``save`` (which always re-read the physical ``_etag``) keep working.

Usage. The lease is checked first (a read in the other container), then the report is written with
an ETag-conditional replace (create when absent) under the monotonic ``collected_at`` rule; a lost
conditional race is retried a bounded number of times.

Errors follow the neighbouring stores: 429 -> ``RateLimitedError``; 412/409/404 inside a
conditional write are races (retried, then ``estate_store_contended``); anything else is
``DependencyTransientError`` (reason ``estate_store_unavailable``). No Cosmos message text is ever
copied into one of our errors. A document that fails validation on read is skipped by ``list``
and treated as absent by ``get`` and the lease operations (a stored record is only ever written
by these classes, so overwriting it self-heals), never an error for the whole list.
"""

from __future__ import annotations

import builtins
import logging
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final, NoReturn
from uuid import uuid4

from azure.core import MatchConditions
from azure.cosmos import PartitionKey
from azure.cosmos.aio import ContainerProxy, CosmosClient, DatabaseProxy
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosBatchOperationError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from pydantic import ValidationError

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
    NeuroSphereError,
    RateLimitedError,
    ValidationIssue,
)

__all__ = [
    "DEFAULT_STATUS_CONTAINER",
    "DEFAULT_USAGE_CONTAINER",
    "ESTATE_PARTITION_KEY_PATHS",
    "STORE_CONTENDED",
    "STORE_UNAVAILABLE",
    "CosmosConnectorLeaseStore",
    "CosmosConnectorStatusRepository",
    "CosmosUsageReportRepository",
    "create_estate_containers",
]

DEFAULT_STATUS_CONTAINER: Final = "connector_status"
DEFAULT_USAGE_CONTAINER: Final = "estate_usage"
ESTATE_PARTITION_KEY_PATHS: Final = ("/customer_id",)
STORE_UNAVAILABLE: Final = "estate_store_unavailable"
STORE_CONTENDED: Final = "estate_store_contended"

_RETRIES: Final = 3
_FORBIDDEN_ID_CHARS: Final = frozenset("/\\?#")
_STATUS_TYPE: Final = "status"
_LEASE_TYPE: Final = "lease"
_USAGE_TYPE: Final = "usage_report"
_log = logging.getLogger("neurosphere.estate")


async def create_estate_containers(
    database: DatabaseProxy,
    *,
    status_container: str = DEFAULT_STATUS_CONTAINER,
    usage_container: str = DEFAULT_USAGE_CONTAINER,
) -> tuple[ContainerProxy, ContainerProxy]:
    """Create (or open) both containers (local emulator and tests; IaC owns every other env)."""
    key = PartitionKey(path=ESTATE_PARTITION_KEY_PATHS[0])
    return (
        await database.create_container_if_not_exists(id=status_container, partition_key=key),
        await database.create_container_if_not_exists(id=usage_container, partition_key=key),
    )


def _check_id(value: str) -> str:
    """Refuse a Cosmos-illegal id character (config and report ids are slugs; belt and braces)."""
    if not value or any(ch in _FORBIDDEN_ID_CHARS or ord(ch) < 0x20 for ch in value):
        detail = "identifier is not a legal document id"
        raise InvalidSchemaError(
            detail, errors=[ValidationIssue("/id", detail)], reason="estate_id_invalid"
        )
    return value


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, NeuroSphereError):
        raise exc
    if getattr(exc, "status_code", None) == 429:
        raise RateLimitedError(1, "estate store throttled the request") from exc
    raise DependencyTransientError("estate store unavailable", reason=STORE_UNAVAILABLE) from exc


def _contended() -> DependencyTransientError:
    return DependencyTransientError("estate store contended", reason=STORE_CONTENDED)


def _document(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not k.startswith("_") and k not in ("id", "doc_type")}


def _physical(row: Mapping[str, Any]) -> str | None:
    value = row.get("_etag")
    return str(value) if value else None


def _race(exc: Exception) -> bool:
    return isinstance(
        exc,
        CosmosResourceExistsError | CosmosAccessConditionFailedError | CosmosResourceNotFoundError,
    )


# --- lease ------------------------------------------------------------------------------------


def _lease_body(lease: ConnectorLease) -> dict[str, Any]:
    doc = lease.model_dump(mode="json")
    doc["id"] = lease.doc_id
    doc["doc_type"] = _LEASE_TYPE
    return doc


def _same(stored: ConnectorLease, lease: ConnectorLease) -> bool:
    return stored.holder == lease.holder and fence_of(stored.etag) == fence_of(lease.etag)


class CosmosConnectorLeaseStore(ConnectorLeaseStore):
    """:class:`ConnectorLeaseStore` on the ``connector_status`` container."""

    def __init__(self, container: ContainerProxy) -> None:
        self._container = container

    @classmethod
    def from_client(
        cls,
        client: CosmosClient,
        *,
        database: str,
        container: str = DEFAULT_STATUS_CONTAINER,
    ) -> CosmosConnectorLeaseStore:
        return cls(client.get_database_client(database).get_container_client(container))

    async def read(
        self, customer_id: str, config_id: str
    ) -> tuple[ConnectorLease | None, str | None]:
        """``(lease, physical _etag)``; the lease is ``None`` when absent or malformed."""
        try:
            row = await self._container.read_item(
                item=_check_id(f"lease:{config_id}"), partition_key=customer_id
            )
        except CosmosResourceNotFoundError:
            return None, None
        except Exception as exc:
            _raise_mapped(exc)
        try:
            return ConnectorLease.model_validate(_document(row)), _physical(row)
        except ValidationError:
            _log.warning("estate lease record invalid", extra={"reason": "estate_record_invalid"})
            return None, _physical(row)

    async def acquire(
        self, customer_id: str, config_id: str, holder: str, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease | None:
        for _ in range(_RETRIES):
            current, physical = await self.read(customer_id, config_id)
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
            try:
                if physical is None:
                    await self._container.create_item(body=_lease_body(lease))
                else:
                    await self._container.replace_item(
                        item=lease.doc_id,
                        body=_lease_body(lease),
                        etag=physical,
                        match_condition=MatchConditions.IfNotModified,
                    )
            except Exception as exc:
                if _race(exc):
                    continue
                _raise_mapped(exc)
            return lease
        return None  # another replica kept winning the race: not ours

    async def renew(
        self, lease: ConnectorLease, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease:
        for _ in range(_RETRIES):
            current, physical = await self.read(lease.customer_id, lease.config_id)
            if current is None or physical is None or not _held(current, lease, now):
                raise LeaseLostError
            renewed = current.model_copy(
                update={"expires_at": now + ttl, "etag": bump_etag(current.etag)}
            )
            try:
                await self._container.replace_item(
                    item=renewed.doc_id,
                    body=_lease_body(renewed),
                    etag=physical,
                    match_condition=MatchConditions.IfNotModified,
                )
            except Exception as exc:
                if _race(exc):
                    continue  # a status batch (or a takeover) touched it: re-read and judge
                _raise_mapped(exc)
            return renewed
        raise _contended()

    async def release(self, lease: ConnectorLease, *, now: datetime) -> None:
        for _ in range(_RETRIES):
            current, physical = await self.read(lease.customer_id, lease.config_id)
            if current is None or physical is None or not _same(current, lease):
                return
            expired = current.model_copy(
                update={"expires_at": min(now, current.expires_at), "etag": bump_etag(current.etag)}
            )
            try:
                await self._container.replace_item(
                    item=expired.doc_id,
                    body=_lease_body(expired),
                    etag=physical,
                    match_condition=MatchConditions.IfNotModified,
                )
            except Exception as exc:
                if _race(exc):
                    continue
                _raise_mapped(exc)
            return
        raise _contended()

    async def holds(self, lease: ConnectorLease, *, now: datetime) -> bool:
        current, _ = await self.read(lease.customer_id, lease.config_id)
        return current is not None and _held(current, lease, now)


def _held(stored: ConnectorLease, lease: ConnectorLease, now: datetime) -> bool:
    return _same(stored, lease) and stored.expires_at > now


# --- status -----------------------------------------------------------------------------------


def _status_body(status: ConnectorStatus) -> dict[str, Any]:
    doc = status.model_dump(mode="json")
    doc["id"] = _check_id(status.doc_id)
    doc["doc_type"] = _STATUS_TYPE
    return doc


class CosmosConnectorStatusRepository(ConnectorStatusRepository):
    """:class:`ConnectorStatusRepository` on the ``connector_status`` container."""

    def __init__(self, container: ContainerProxy) -> None:
        self._container = container
        self._leases = CosmosConnectorLeaseStore(container)

    @classmethod
    def from_client(
        cls,
        client: CosmosClient,
        *,
        database: str,
        container: str = DEFAULT_STATUS_CONTAINER,
    ) -> CosmosConnectorStatusRepository:
        return cls(client.get_database_client(database).get_container_client(container))

    @property
    def leases(self) -> CosmosConnectorLeaseStore:
        """The lease store over the same container (the fence of :meth:`save`)."""
        return self._leases

    async def _read(
        self, customer_id: str, config_id: str
    ) -> tuple[ConnectorStatus | None, str | None]:
        try:
            row = await self._container.read_item(
                item=_check_id(f"status:{config_id}"), partition_key=customer_id
            )
        except CosmosResourceNotFoundError:
            return None, None
        except Exception as exc:
            _raise_mapped(exc)
        try:
            return ConnectorStatus.model_validate(_document(row)), _physical(row)
        except ValidationError:
            _log.warning("estate status record invalid", extra={"reason": "estate_record_invalid"})
            return None, _physical(row)

    async def get(self, customer_id: str, config_id: str) -> ConnectorStatus | None:
        return (await self._read(customer_id, config_id))[0]

    async def list(self, customer_id: str, *, limit: int = 200) -> Sequence[ConnectorStatus]:
        bound = clamp_limit(limit)
        sql = "SELECT TOP @limit * FROM c WHERE c.doc_type = @doc_type ORDER BY c.config_id ASC"
        params = [
            {"name": "@limit", "value": bound},
            {"name": "@doc_type", "value": _STATUS_TYPE},
        ]
        try:
            rows = [
                row
                async for row in self._container.query_items(
                    sql, parameters=params, partition_key=customer_id
                )
            ]
        except Exception as exc:
            _raise_mapped(exc)
        found: builtins.list[ConnectorStatus] = []
        for row in rows:
            try:
                found.append(ConnectorStatus.model_validate(_document(row)))
            except ValidationError:
                _log.warning(
                    "estate status record skipped", extra={"reason": "estate_record_invalid"}
                )
        found.sort(key=lambda s: s.config_id)
        return found[:bound]

    async def save(self, status: ConnectorStatus, *, lease: ConnectorLease, now: datetime) -> None:
        if (lease.customer_id, lease.config_id) != (status.customer_id, status.config_id):
            raise LeaseLostError
        body = _status_body(status)
        for _ in range(_RETRIES):
            current, physical = await self._leases.read(status.customer_id, status.config_id)
            if current is None or physical is None or not _held(current, lease, now):
                raise LeaseLostError
            operations: builtins.list[tuple[Any, ...]] = [
                ("replace", (current.doc_id, _lease_body(current)), {"if_match_etag": physical}),
                ("upsert", (body,)),
            ]
            try:
                await self._container.execute_item_batch(
                    batch_operations=operations, partition_key=status.customer_id
                )
            except CosmosBatchOperationError as exc:
                if exc.error_index == 0 and exc.status_code in (404, 412):
                    continue  # the lease moved under us: re-read and judge it again
                _raise_mapped(exc)
            except Exception as exc:
                _raise_mapped(exc)
            return
        raise _contended()

    async def save_static(self, status: ConnectorStatus) -> bool:
        body = _status_body(status)
        for _ in range(_RETRIES):
            current, physical = await self._read(status.customer_id, status.config_id)
            if current is not None and current.model_dump(
                exclude={"updated_at"}
            ) == status.model_dump(exclude={"updated_at"}):
                return False
            try:
                if physical is None:
                    await self._container.create_item(body=body)
                else:
                    await self._container.replace_item(
                        item=status.doc_id,
                        body=body,
                        etag=physical,
                        match_condition=MatchConditions.IfNotModified,
                    )
            except Exception as exc:
                if _race(exc):
                    continue
                _raise_mapped(exc)
            return True
        raise _contended()


# --- usage ------------------------------------------------------------------------------------


def _collected(report: UsageReport) -> datetime:
    return datetime.fromisoformat(report.collected_at.root.replace("Z", "+00:00"))


class CosmosUsageReportRepository(UsageReportRepository):
    """:class:`UsageReportRepository` on the ``estate_usage`` container.

    ``leases`` is the store the fence reads (the same ``connector_status`` lease documents the
    runner holds); the two containers are separate, so the check and the write are not atomic
    (see the module docstring and the monotonic rule that makes a stale write harmless).
    """

    def __init__(self, container: ContainerProxy, leases: ConnectorLeaseStore) -> None:
        self._container = container
        self._leases = leases

    @classmethod
    def from_client(
        cls,
        client: CosmosClient,
        *,
        database: str,
        container: str = DEFAULT_USAGE_CONTAINER,
        lease_container: str = DEFAULT_STATUS_CONTAINER,
        leases: ConnectorLeaseStore | None = None,
    ) -> CosmosUsageReportRepository:
        db = client.get_database_client(database)
        store = leases or CosmosConnectorLeaseStore(db.get_container_client(lease_container))
        return cls(db.get_container_client(container), store)

    async def _read(
        self, customer_id: str, report_id: str
    ) -> tuple[UsageReport | None, str | None]:
        try:
            row = await self._container.read_item(
                item=_check_id(report_id), partition_key=customer_id
            )
        except CosmosResourceNotFoundError:
            return None, None
        except Exception as exc:
            _raise_mapped(exc)
        try:
            return UsageReport.model_validate(_document(row)), _physical(row)
        except ValidationError:
            _log.warning("estate usage record invalid", extra={"reason": "estate_record_invalid"})
            return None, _physical(row)

    async def put(self, report: UsageReport, *, lease: ConnectorLease, now: datetime) -> bool:
        customer, report_id = report.customer_id.root, _check_id(report.report_id.root)
        if lease.customer_id != customer or not await self._leases.holds(lease, now=now):
            raise LeaseLostError
        body = report.model_dump(mode="json")
        body["id"] = report_id
        body["doc_type"] = _USAGE_TYPE
        for _ in range(_RETRIES):
            current, physical = await self._read(customer, report_id)
            if current is not None and _collected(current) > _collected(report):
                return False
            try:
                if physical is None:
                    await self._container.create_item(body=body)
                else:
                    await self._container.replace_item(
                        item=report_id,
                        body=body,
                        etag=physical,
                        match_condition=MatchConditions.IfNotModified,
                    )
            except Exception as exc:
                if _race(exc):
                    continue  # re-read: the newer-wins comparison runs against the winner
                _raise_mapped(exc)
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
        bound = clamp_limit(limit)
        where = ["c.doc_type = @doc_type"]
        params: builtins.list[dict[str, object]] = [
            {"name": "@limit", "value": bound},
            {"name": "@doc_type", "value": _USAGE_TYPE},
        ]
        if report_id_prefix:
            # A half-open string range is the prefix match (the document id is the report id).
            end = report_id_prefix[:-1] + chr(ord(report_id_prefix[-1]) + 1)
            where.append("c.id >= @prefix AND c.id < @prefix_end")
            params.append({"name": "@prefix", "value": report_id_prefix})
            params.append({"name": "@prefix_end", "value": end})
        if period_from is not None:
            where.append("c.period_start >= @period_from")
            params.append({"name": "@period_from", "value": period_stamp(period_from)})
        sql = f"SELECT TOP @limit * FROM c WHERE {' AND '.join(where)} ORDER BY c.id ASC"  # noqa: S608 - fixed clauses, values are parameters
        try:
            rows = [
                row
                async for row in self._container.query_items(
                    sql, parameters=params, partition_key=customer_id
                )
            ]
        except Exception as exc:
            _raise_mapped(exc)
        found: builtins.list[UsageReport] = []
        for row in rows:
            try:
                found.append(UsageReport.model_validate(_document(row)))
            except ValidationError:
                _log.warning(
                    "estate usage record skipped", extra={"reason": "estate_record_invalid"}
                )
        found.sort(key=lambda r: r.report_id.root)
        return found[:bound]
