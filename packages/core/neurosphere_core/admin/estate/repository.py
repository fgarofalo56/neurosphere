"""Abstract stores of the estate foundation (PRP-117): status, lease and usage reports.

No vendor import here. Cosmos classes (PRP-117 item 4) subclass these over two containers,
``connector_status`` (status and lease documents) and ``estate_usage``, both partitioned by
``/customer_id``. A Cosmos transactional batch covers ONE container, so the two fences differ:

* status: the status write and the lease check are ONE transactional batch (both documents live in
  ``connector_status``);
* usage: the lease is checked first (a read of the lease document), then the report is written
  with an ETag-conditional replace (create when absent). The write never replaces a stored report
  whose ``collected_at`` is newer than the incoming one (see :meth:`UsageReportRepository.put`).
  The lease check and the write are not atomic: a lease lost in between can let one stale write
  through, which the monotonic rule makes harmless (the newer holder's report wins on its write).

Every read and write takes the customer id explicitly (it is the partition key); nothing infers it.
``now`` is passed in by the caller (the runner's clock) so tests run on a fake clock.

Fencing: ``save`` and ``put`` take the :class:`ConnectorLease` the writer believes it holds. The
write is refused with :class:`LeaseLostError` unless the stored lease still has that holder and
ETag and has not expired at ``now``. A runner that lost its lease therefore cannot write status or
usage over the new holder, even if it never noticed.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_core.admin.estate.models import ConnectorLease, ConnectorStatus
from neurosphere_core.errors import StaleVersionError

__all__ = [
    "LEASE_LOST",
    "MAX_LIST",
    "ConnectorLeaseStore",
    "ConnectorStatusRepository",
    "LeaseLostError",
    "UsageReportRepository",
]

LEASE_LOST: Final = "connector_lease_lost"
MAX_LIST: Final = 500


class LeaseLostError(StaleVersionError):
    """The writer lease is expired, taken over or released (reason ``connector_lease_lost``)."""

    def __init__(self) -> None:
        super().__init__(reason=LEASE_LOST)


class ConnectorLeaseStore(ABC):
    """Per-config lease with expiry and ETag semantics."""

    @abstractmethod
    async def acquire(
        self, customer_id: str, config_id: str, holder: str, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease | None:
        """Take the lease; ``None`` when another holder's lease has not expired.

        The same holder re-acquiring its own live lease gets a fresh one (new ETag).
        """

    @abstractmethod
    async def renew(
        self, lease: ConnectorLease, *, now: datetime, ttl: timedelta
    ) -> ConnectorLease:
        """Extend a lease still held. Raises :class:`LeaseLostError` on a stale ETag or holder."""

    @abstractmethod
    async def release(self, lease: ConnectorLease, *, now: datetime) -> None:
        """Give the lease up if still held (a lost lease is ignored, never an error)."""

    @abstractmethod
    async def holds(self, lease: ConnectorLease, *, now: datetime) -> bool:
        """True while the stored lease equals ``lease`` (holder, ETag) and has not expired."""


class ConnectorStatusRepository(ABC):
    """One status document per config."""

    @abstractmethod
    async def get(self, customer_id: str, config_id: str) -> ConnectorStatus | None: ...

    @abstractmethod
    async def list(self, customer_id: str, *, limit: int = 200) -> Sequence[ConnectorStatus]:
        """At most ``limit`` (max 500) documents for one customer, sorted by ``config_id``."""

    @abstractmethod
    async def save(self, status: ConnectorStatus, *, lease: ConnectorLease, now: datetime) -> None:
        """Write under the lease fence (:class:`LeaseLostError` when it is no longer held)."""

    @abstractmethod
    async def save_static(self, status: ConnectorStatus) -> bool:
        """Write a status that needs no run (``not_built``, ``idle``): skipped when the stored
        document already says the same (everything but ``updated_at``). True when written."""


class UsageReportRepository(ABC):
    """Aggregate usage reports, one document per ``(customer_id, report_id)`` (idempotent)."""

    @abstractmethod
    async def put(self, report: UsageReport, *, lease: ConnectorLease, now: datetime) -> bool:
        """Upsert under the lease fence (:class:`LeaseLostError` when it is no longer held).

        Monotonic: a stored report with a NEWER ``collected_at`` is kept and the incoming one is
        ignored; an equal or newer incoming report replaces it. Returns ``True`` when the report
        was stored and ``False`` when it was ignored as older (never an error). The write is
        ETag-conditional: a concurrent change retries the comparison, never overwrites blindly.
        """

    @abstractmethod
    async def get(self, customer_id: str, report_id: str) -> UsageReport | None: ...

    @abstractmethod
    async def list(self, customer_id: str, *, limit: int = 200) -> Sequence[UsageReport]:
        """At most ``limit`` (max 500) reports for one customer, sorted by ``report_id``."""
