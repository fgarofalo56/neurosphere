"""The notification outbox (``notifications.outbox.OutboxStore``) on ``notification_outbox``.

Partition ``customer_id``, one row per notification, each with its own expiry. The etag is the
claim: two workers that read the same row cannot both replace it, exactly as with Cosmos
``IfNotModified``. Rows hold the contract fields plus ``ttl``; no body and no recipient.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

from neurosphere_core.errors import DependencyTransientError, NotFoundError, StaleVersionError
from neurosphere_core.notifications.models import NotificationDelivery
from neurosphere_core.notifications.outbox import OutboxEntry, format_timestamp
from neurosphere_core.platform.errors import AlreadyExistsError
from pydantic import ValidationError

from neurosphere_adapters_postgres.collection import (
    ETAG_FIELD,
    Partition,
    PgCollection,
    PgQuery,
)
from neurosphere_adapters_postgres.dataplane.common import store_errors
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PgNotificationOutboxStore"]

OUTBOX_CONTAINER: Final = "notification_outbox"
#: As ``notifications.cosmos_store`` (which imports the Cosmos SDK); a test pins them equal.
DEFAULT_ROW_TTL_SECONDS: Final = 30 * 24 * 3600
DEDUP_TTL_MARGIN_SECONDS: Final = 24 * 3600
MAX_ROW_TTL_SECONDS: Final = 2_147_483_647
_MAX_LIST: Final = 500
_DUE_STATUSES: Final = ("pending", "sending")
_UNAVAILABLE: Final = "notification_store_unavailable"
_FIELDS: Final = (
    "id",
    "status",
    "next_attempt_at",
    "dedup_key",
    "created_at",
    "channel_id",
    "last_error_code",
)


def _partition(customer_id: str) -> Partition:
    return {"customer_id": customer_id}


def _unavailable() -> Any:
    return store_errors(_UNAVAILABLE, "notification store unavailable")


def _entry(row: Mapping[str, Any]) -> OutboxEntry:
    document = {k: v for k, v in row.items() if k not in (ETAG_FIELD, "id", "ttl")}
    try:
        ttl = row.get("ttl")
        return OutboxEntry(
            NotificationDelivery.model_validate(document),
            str(row.get(ETAG_FIELD, "")),
            ttl if isinstance(ttl, int) and not isinstance(ttl, bool) and ttl > 0 else None,
        )
    except ValidationError as exc:
        raise DependencyTransientError(
            "stored notification row failed validation",
            reason="notification_record_invalid",
            upstream_invalid=True,
        ) from exc


class PgNotificationOutboxStore:
    def __init__(self, db: PgDatabase, *, row_ttl_seconds: int = DEFAULT_ROW_TTL_SECONDS) -> None:
        if row_ttl_seconds <= 0:
            raise ValueError("row_ttl_seconds must be positive")
        if row_ttl_seconds > MAX_ROW_TTL_SECONDS:
            raise ValueError("row_ttl_seconds exceeds the Cosmos maximum")
        self._rows = PgCollection(db, OUTBOX_CONTAINER, fields=_FIELDS, allow_cross_partition=True)
        self._ttl = row_ttl_seconds

    def _ttl_for(self, dedup_window_seconds: int = 0, *, current: int | None = None) -> int:
        ttl = self._ttl
        if dedup_window_seconds > 0:
            ttl = max(ttl, dedup_window_seconds + DEDUP_TTL_MARGIN_SECONDS)
        if current is not None:
            ttl = max(ttl, current)
        return min(ttl, MAX_ROW_TTL_SECONDS)

    @staticmethod
    def _body(delivery: NotificationDelivery, ttl: int) -> dict[str, Any]:
        body = delivery.model_dump(mode="json", exclude_none=True)
        body["id"] = delivery.notification_id.root
        body["ttl"] = ttl
        return body

    async def create_if_absent(
        self, delivery: NotificationDelivery, *, dedup_window_seconds: int = 0
    ) -> tuple[OutboxEntry, bool]:
        ttl = self._ttl_for(dedup_window_seconds)
        partition = _partition(delivery.customer_id.root)
        try:
            with _unavailable():
                row = await self._rows.insert(partition, self._body(delivery, ttl), ttl_seconds=ttl)
        except AlreadyExistsError:
            existing = await self.get(delivery.customer_id.root, delivery.notification_id.root)
            if existing is None:  # expired between the conflict and the read
                raise DependencyTransientError(
                    "notification store unavailable", reason=_UNAVAILABLE
                ) from None
            return existing, False
        return _entry(row), True

    async def get(self, customer_id: str, notification_id: str) -> OutboxEntry | None:
        with _unavailable():
            row = await self._rows.get(_partition(customer_id), notification_id)
        return None if row is None else _entry(row)

    async def find_by_dedup(
        self, customer_id: str, dedup_key: str, *, since: datetime
    ) -> OutboxEntry | None:
        query = PgQuery(
            limit=1,
            eq=(("dedup_key", dedup_key),),
            compare=(("created_at", ">=", format_timestamp(since)),),
            order="created_at",
        )
        with _unavailable():
            rows = await self._rows.query(_partition(customer_id), query)
        return _entry(rows[0]) if rows else None

    async def due(
        self, *, now: datetime, limit: int, customer_id: str | None = None
    ) -> list[OutboxEntry]:
        limit = max(1, min(limit, _MAX_LIST))
        found: list[OutboxEntry] = []
        for status in _DUE_STATUSES:
            query = PgQuery(
                limit=limit,
                eq=(("status", status),),
                compare=(("next_attempt_at", "<=", format_timestamp(now)),),
                order="next_attempt_at",
            )
            with _unavailable():
                if customer_id is None:  # the Protocol's bounded scan of every customer
                    rows = await self._rows.query_everything(query)
                else:
                    rows = await self._rows.query(_partition(customer_id), query)
            found.extend(_entry(row) for row in rows)
        found.sort(
            key=lambda e: (
                e.delivery.next_attempt_at.root if e.delivery.next_attempt_at else "",
                e.delivery.notification_id.root,
            )
        )
        return found[:limit]

    async def list_deliveries(
        self,
        customer_id: str,
        *,
        status: str | None = None,
        channel_id: str | None = None,
        limit: int = 100,
        newest_first: bool = False,
    ) -> list[OutboxEntry]:
        eq = tuple(
            (field, value)
            for field, value in (("status", status), ("channel_id", channel_id))
            if value is not None
        )
        query = PgQuery(
            limit=max(1, min(limit, _MAX_LIST)),
            eq=eq,
            order="created_at",
            descending=newest_first,
        )
        with _unavailable():
            rows = await self._rows.query(_partition(customer_id), query)
        return [_entry(row) for row in rows]

    async def count_deliveries(self, customer_id: str, *, channel_id: str, status: str) -> int:
        query = PgQuery(limit=1, eq=(("channel_id", channel_id), ("status", status)))
        with _unavailable():
            return await self._rows.count(_partition(customer_id), query)

    async def last_error_code(self, customer_id: str, channel_id: str) -> str | None:
        for status in ("failed", "dead_lettered"):
            query = PgQuery(
                limit=1,
                eq=(("channel_id", channel_id), ("status", status)),
                present=("last_error_code",),
                order="created_at",
                descending=True,
            )
            with _unavailable():
                rows = await self._rows.query(_partition(customer_id), query)
            if rows:
                value = rows[0].get("last_error_code")
                return value if isinstance(value, str) else None
        return None

    async def replace(self, entry: OutboxEntry, delivery: NotificationDelivery) -> OutboxEntry:
        ttl = self._ttl_for(current=entry.ttl_seconds)
        try:
            with _unavailable():
                row = await self._rows.replace(
                    _partition(delivery.customer_id.root),
                    self._body(delivery, ttl),
                    if_match=entry.etag,
                    ttl_seconds=ttl,
                )
        except (StaleVersionError, NotFoundError) as exc:
            raise StaleVersionError(
                "outbox row changed since it was read", reason="etag_mismatch"
            ) from exc
        return _entry(row)
