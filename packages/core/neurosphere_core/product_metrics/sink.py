"""The copilot usage sink (PRP-134 item 3).

The copilot router calls a sink at two points of a turn. The contract:

* The default is :class:`NoopUsageSink`; with no sink installed a turn behaves exactly as before.
* Methods are synchronous and return at once. :class:`StoreUsageSink` schedules the write on the
  running loop and never awaits it, so a slow or failing store cannot slow or fail a turn.
* A failed write is dropped and logged with a reason code and an error type, never with a
  principal, a digest, a question or an answer. There is no retry queue.
* At most ``max_pending`` writes are in flight; past that new ones are dropped (and counted in
  :attr:`StoreUsageSink.dropped`).
* The sink receives the pseudonymous principal id only to compute the week digest. It stores the
  digest, never the id. It never receives a question, an answer or a conversation id.
* One record per turn: the active-user document is idempotent on the digest, and the turn document
  is create-only on the caller's ``turn_id``, so a repeated call writes nothing new.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_core.product_metrics.digest import iso_week, week_digest
from neurosphere_core.product_metrics.settings import DEFAULT_TTL_DAYS
from neurosphere_core.product_metrics.store import OUTCOMES, Outcome, UsageStore

__all__ = ["NoopUsageSink", "StoreUsageSink", "UsageSink", "outcome_of"]

_LOG: Final = logging.getLogger("neurosphere_core.product_metrics")
_SEEN_CAP: Final = 10_000


def outcome_of(event_name: str) -> Outcome | None:
    """The outcome of a terminal copilot event name, or ``None`` for any other event."""
    return event_name if event_name in OUTCOMES else None  # type: ignore[return-value]


@runtime_checkable
class UsageSink(Protocol):
    def record_turn_started(self, customer_id: str, principal_id: str) -> None: ...

    def record_turn_finished(
        self, customer_id: str, turn_id: str, outcome: str, latency_ms: int
    ) -> None: ...


class NoopUsageSink:
    def record_turn_started(self, customer_id: str, principal_id: str) -> None:
        return None

    def record_turn_finished(
        self, customer_id: str, turn_id: str, outcome: str, latency_ms: int
    ) -> None:
        return None


class StoreUsageSink:
    def __init__(
        self,
        store: UsageStore,
        *,
        clock: Callable[[], datetime] | None = None,
        ttl_days: int = DEFAULT_TTL_DAYS,
        salt: str = "",
        max_pending: int = 256,
        write_timeout_seconds: float = 2.0,
    ) -> None:
        self._store = store
        self._clock = clock or (lambda: datetime.now(UTC))
        self._ttl = ttl_days * 86_400
        self._salt = salt
        self._max_pending = max_pending
        self._timeout = write_timeout_seconds
        self._tasks: set[asyncio.Task[None]] = set()
        # (customer, digest) already written in this process: skips a store call per turn.
        self._seen: OrderedDict[tuple[str, str], None] = OrderedDict()
        self.dropped = 0

    def record_turn_started(self, customer_id: str, principal_id: str) -> None:
        week = iso_week(self._clock())
        digest = week_digest(customer_id, week, principal_id, salt=self._salt)
        key = (customer_id, digest)
        if key in self._seen:
            self._seen.move_to_end(key)
            return
        self._schedule(self._write_active(customer_id, week, digest, key), "active_user")

    def record_turn_finished(
        self, customer_id: str, turn_id: str, outcome: str, latency_ms: int
    ) -> None:
        kind = outcome_of(outcome)
        if kind is None or latency_ms < 0:
            return
        week = iso_week(self._clock())
        self._schedule(
            self._store.record_turn(
                customer_id, week, turn_id, kind, int(latency_ms), ttl_seconds=self._ttl
            ),
            "turn",
        )

    async def _write_active(
        self, customer_id: str, week: str, digest: str, key: tuple[str, str]
    ) -> bool:
        created = await self._store.record_active_user(
            customer_id, week, digest, ttl_seconds=self._ttl
        )
        self._seen[key] = None
        while len(self._seen) > _SEEN_CAP:
            self._seen.popitem(last=False)
        return created

    def _schedule(self, work: Coroutine[Any, Any, Any], kind: str) -> None:
        if len(self._tasks) >= self._max_pending:
            work.close()
            self.dropped += 1
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            work.close()
            self.dropped += 1
            return
        task = loop.create_task(self._guard(work, kind))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _guard(self, work: Coroutine[Any, Any, Any], kind: str) -> None:
        try:
            await asyncio.wait_for(work, timeout=self._timeout)
        except Exception as exc:  # a usage record must never surface anywhere
            self.dropped += 1
            _LOG.warning(
                "usage record dropped",
                extra={
                    "usage_kind": kind,
                    "usage_reason": "write_failed",
                    "error_type": type(exc).__name__,
                },
            )

    async def drain(self) -> None:
        """Wait for in-flight writes (tests and shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
