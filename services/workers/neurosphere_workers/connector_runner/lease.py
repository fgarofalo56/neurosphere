"""Per-config lease handle and renewal (PRP-117; pattern: ``actions.executor._LeaseKeeper``).

``LeaseHandle`` wraps the lease a runner holds. ``run_with_lease`` runs one unit of work while a
renewal task extends the lease; when the lease is lost (taken over, or expired because renewals
failed) the work is cancelled and :class:`LeaseLostError` is raised. Before every status or usage
write the runner calls ``ensure``, which also trips on local expiry, so a stalled runner that
never noticed still cannot write over the new holder. The store fences the write as well.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Coroutine
from datetime import datetime, timedelta
from typing import Any, TypeVar

from neurosphere_core.admin.estate import ConnectorLease, ConnectorLeaseStore, LeaseLostError

from neurosphere_workers.connector_runner.reasons import reason_of

__all__ = ["Clock", "LeaseHandle", "Sleep", "run_with_lease"]

Clock = Callable[[], datetime]
Sleep = Callable[[float], Awaitable[object]]
_T = TypeVar("_T")
_log = logging.getLogger("neurosphere.workers.connector_runner")


class LeaseHandle:
    def __init__(
        self, store: ConnectorLeaseStore, lease: ConnectorLease, *, clock: Clock, ttl: timedelta
    ) -> None:
        self._store = store
        self._lease = lease
        self._clock = clock
        self._ttl = ttl
        self.lost = False

    @property
    def lease(self) -> ConnectorLease:
        return self._lease

    @property
    def now(self) -> datetime:
        return self._clock()

    def ensure(self) -> None:
        """Raise :class:`LeaseLostError` unless the lease is believed held right now."""
        if self.lost or self._clock() >= self._lease.expires_at:
            self.lost = True
            raise LeaseLostError

    async def renew(self) -> None:
        try:
            self._lease = await self._store.renew(self._lease, now=self._clock(), ttl=self._ttl)
        except LeaseLostError:
            self.lost = True
            raise

    async def release(self) -> None:
        if self.lost:
            return
        with contextlib.suppress(Exception):
            await self._store.release(self._lease, now=self._clock())


async def run_with_lease(  # noqa: UP047 (CodeQL: no PEP 695 with a nested def)
    handle: LeaseHandle,
    work: Coroutine[Any, Any, _T],
    *,
    renew_every: float,
    sleep: Sleep,
) -> _T:
    """Run ``work`` while renewing every ``renew_every`` seconds; stop it if the lease is lost."""
    task = asyncio.ensure_future(work)

    async def renewer() -> None:
        while True:
            await sleep(renew_every)
            try:
                await handle.renew()
            except LeaseLostError:
                task.cancel()
                return
            except Exception as exc:  # store outage: retry, but never outlive the local expiry
                _log.warning(
                    "connector lease renewal failed",
                    extra={
                        "event": "worker.connector_lease_renewal_failed",
                        "reason": reason_of(exc),
                    },
                )
                try:
                    handle.ensure()
                except LeaseLostError:
                    task.cancel()
                    return

    renew_task = asyncio.ensure_future(renewer())
    try:
        return await task
    except asyncio.CancelledError:
        if handle.lost:
            raise LeaseLostError from None
        raise
    finally:
        renew_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await renew_task
