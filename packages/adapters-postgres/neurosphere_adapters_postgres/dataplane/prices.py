"""``PriceSnapshotStore`` on the ``price_snapshots`` table (partition ``snapshot_id``).

Snapshots are global (no customer), append-only and few. :class:`PgPriceSnapshotRows` is the
asynchronous core; :class:`PgPriceSnapshotStore` is the synchronous Protocol over it, for callers
that run it in a thread (``asyncio.to_thread``): it submits to the loop that owns the pool and
refuses a call from that loop, which would never return.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from datetime import date
from typing import Any, Final, TypeVar

from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.ledger.prices import PriceVersion
from neurosphere_core.platform.errors import AlreadyExistsError
from neurosphere_core.pricing.models import PriceSnapshot
from neurosphere_core.pricing.store import ResolvedTokenPrice, SnapshotConflictError
from pydantic import ValidationError

from neurosphere_adapters_postgres.collection import PgCollection, PgQuery
from neurosphere_adapters_postgres.dataplane.common import body_of, store_errors
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["MAX_SNAPSHOTS", "PgPriceSnapshotRows", "PgPriceSnapshotStore"]

#: As ``CosmosPriceSnapshotStore``; a test pins them equal.
MAX_SNAPSHOTS: Final = 1_000
PRICE_CONTAINER: Final = "price_snapshots"
_UNAVAILABLE: Final = "price_snapshot_store_unavailable"
_SYNC_TIMEOUT_SECONDS: Final = 60.0

_T = TypeVar("_T")


def _unavailable() -> Any:
    return store_errors(_UNAVAILABLE, "price snapshot store unavailable")


def _snapshot(document: dict[str, Any]) -> PriceSnapshot:
    body = {k: v for k, v in body_of(document).items() if k != "id"}
    try:
        return PriceSnapshot.model_validate(body)
    except ValidationError as exc:
        raise DependencyTransientError(
            "stored price snapshot failed validation",
            reason="price_snapshot_record_invalid",
            upstream_invalid=True,
        ) from exc


class PgPriceSnapshotRows:
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(
            db,
            PRICE_CONTAINER,
            fields=("effective_date", "clouds"),
            allow_cross_partition=True,
        )

    async def get(self, snapshot_id: str) -> PriceSnapshot | None:
        with _unavailable():
            row = await self._rows.get({"snapshot_id": snapshot_id}, snapshot_id)
        return None if row is None else _snapshot(row)

    async def put(self, snapshot: PriceSnapshot) -> bool:
        body = snapshot.model_dump(mode="json")
        body["id"] = snapshot.snapshot_id
        with _unavailable():
            try:
                await self._rows.insert({"snapshot_id": snapshot.snapshot_id}, body)
                return True
            except AlreadyExistsError:
                pass  # create-only: compare, never overwrite
        existing = await self.get(snapshot.snapshot_id)
        if existing is None:
            raise DependencyTransientError("price snapshot store unavailable", reason=_UNAVAILABLE)
        if existing.content_hash == snapshot.content_hash:
            return False
        raise SnapshotConflictError(
            f"snapshot {snapshot.snapshot_id!r} already exists with a different content_hash"
        )

    async def list(self, cloud: str | None = None, on: date | None = None) -> list[PriceSnapshot]:
        """Newest first. Fails loudly above ``MAX_SNAPSHOTS`` rather than truncating."""
        query = PgQuery(
            limit=MAX_SNAPSHOTS + 1,
            contains=() if cloud is None else (("clouds", [cloud]),),
            compare=() if on is None else (("effective_date", "<=", on.isoformat()),),
        )
        with _unavailable():
            rows = await self._rows.query_everything(query)
        if len(rows) > MAX_SNAPSHOTS:
            raise DependencyTransientError(
                "price snapshot set exceeds the supported bound", reason="price_set_too_large"
            )
        snapshots = [_snapshot(row) for row in rows]
        return sorted(snapshots, key=lambda s: (s.effective_date, s.snapshot_id), reverse=True)


class PgPriceSnapshotStore:
    """The synchronous Protocol. Build it on the loop that owns ``db``; call it from a thread."""

    def __init__(self, db: PgDatabase, *, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._db = db
        self._rows = PgPriceSnapshotRows(db)
        self._loop = loop
        self._versions: dict[str, PriceVersion] = {}

    def _run(self, call: Coroutine[Any, Any, _T]) -> _T:
        loop = self._loop or self._db.loop
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None and (loop is None or running is loop):
            call.close()
            raise RuntimeError(
                "PgPriceSnapshotStore is synchronous: call it with asyncio.to_thread, never on "
                "the event loop"
            )
        if loop is None or not loop.is_running():
            call.close()
            raise RuntimeError("PgPriceSnapshotStore has no running loop to work on")
        future = asyncio.run_coroutine_threadsafe(call, loop)
        try:
            return future.result(_SYNC_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            future.cancel()  # cancels the task on the pool's loop
            raise DependencyTransientError(
                "price snapshot store unavailable", reason=_UNAVAILABLE
            ) from exc

    def put(self, snapshot: PriceSnapshot) -> bool:
        return self._run(self._rows.put(snapshot))

    def get(self, snapshot_id: str) -> PriceSnapshot | None:
        return self._run(self._rows.get(snapshot_id))

    def list_snapshots(self, cloud: str | None = None) -> list[PriceSnapshot]:
        return self._run(self._rows.list(cloud))

    def resolve(self, cloud: str, on: date) -> PriceSnapshot | None:
        snapshots = self._run(self._rows.list(cloud, on))
        return snapshots[0] if snapshots else None

    def resolve_token_price(
        self,
        cloud: str,
        provider: str | None,
        model: str | None,
        model_version: str | None,
        on: date,
    ) -> ResolvedTokenPrice | None:
        if provider is None or model is None:
            return None
        for snapshot in self._run(self._rows.list(cloud, on)):
            version = self._versions.get(snapshot.snapshot_id)
            if version is None:
                version = self._versions[snapshot.snapshot_id] = snapshot.to_price_version()
            rate = version.rate_for(provider, model, model_version)
            if rate is not None:
                return ResolvedTokenPrice(snapshot, version, rate)
        return None
