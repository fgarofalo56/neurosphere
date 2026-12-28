"""``ActionExecutorWorker``: polls ``executing`` intents and runs them through the executor.

Built on the PRP-05 runtime base (:class:`~neurosphere_workers.runtime.Worker`), so it inherits
graceful drain, health and the runner loop. The work source is the intent store itself
(``IntentStore.list_in_states(("executing",))``), not an event stream: the "checkpoint" is only
the poll instant and carries no position, because the durable progress lives in each intent's
``ExecutionRecord`` and the ETag'd lease decides who runs it. Intents whose lease is live and
held by another worker are left out of the batch.

Per-intent failures never fail the batch: the executor reports them and either ends the intent or
leaves it in ``executing`` for a later poll. An unexpected exception is logged (intent id only)
and the lease lapses, so another pass or worker resumes through verify, never through a second
apply.

An intent left in ``executing`` is never fetched again at once (the runner only idles on an empty
fetch, so that would be a hot loop). Two delays apply, whichever ends later:

* the durable ``retry_at`` the executor recorded for a transient failure (every worker honours it,
  also after a restart);
* this process's own pause for a pass that changed nothing it could record: emergency disable, an
  open apply window, a store or audit outage, a crash. It starts at one second, doubles to
  ``MAX_LOCAL_PAUSE`` and is forgotten when the intent leaves ``executing``.

Paused intents never use up the batch: the scan reads a full page and takes the first
``batch_limit`` that may run now.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final

from neurosphere_core.actions import IntentKey, IntentStore, StoredIntent
from neurosphere_core.paging.models import MAX_PAGE_SIZE

from neurosphere_workers.actions.executor import (
    ActionExecutor,
    ExecutionReport,
    logger,
    retry_not_before,
)
from neurosphere_workers.runtime import Batch, BatchOutcome, Worker

__all__ = ["DEFAULT_BATCH_LIMIT", "MAX_LOCAL_PAUSE", "ActionExecutorWorker"]

DEFAULT_BATCH_LIMIT: Final = 25
#: Longest pause of an intent whose last pass recorded nothing. Short, because lifting the
#: emergency disable must take effect within it.
MAX_LOCAL_PAUSE: Final = timedelta(seconds=30)
_FIRST_LOCAL_PAUSE: Final = timedelta(seconds=1)

Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ActionExecutorWorker(Worker):
    partition_key = "action-executor"

    def __init__(
        self,
        executor: ActionExecutor,
        store: IntentStore,
        *,
        batch_limit: int = DEFAULT_BATCH_LIMIT,
        clock: Clock = _utc_now,
    ) -> None:
        if not isinstance(executor, ActionExecutor):
            raise TypeError("executor must be an ActionExecutor (it carries the kill switch)")
        self._executor = executor
        self._store = store
        self._limit = batch_limit
        self._clock = clock
        self.reports: list[ExecutionReport] = []
        self._paused: dict[IntentKey, tuple[datetime, timedelta]] = {}

    def _claimable(self, stored: StoredIntent, now: datetime) -> bool:
        paused = self._paused.get(stored.key)
        if paused is not None and paused[0] > now:
            return False
        retry_at = retry_not_before(stored)
        if retry_at is not None and retry_at > now:
            return False
        record = stored.execution
        if record is None or record.lease_owner is None:
            return True
        if record.lease_owner == self._executor.worker_id:
            return True
        return record.lease_expires_at is None or record.lease_expires_at <= now

    async def fetch_batch(self, checkpoint: str | None) -> Batch | None:
        now = self._clock()
        rows = await self._store.list_in_states(("executing",), limit=MAX_PAGE_SIZE)
        present = {s.key for s in rows}
        self._paused = {key: pause for key, pause in self._paused.items() if key in present}
        keys = tuple(s.key for s in rows if self._claimable(s, now))[: self._limit]
        if not keys:
            return None
        return Batch(items=keys, checkpoint=now.isoformat())

    async def process_batch(self, batch: Batch) -> BatchOutcome:
        reports: list[ExecutionReport] = []
        for item in batch.items:
            if not isinstance(item, IntentKey):
                continue
            try:
                report = await self._executor.execute(item)
            except Exception:
                self._pause(item)
                logger.exception(
                    "executor pass crashed; the lease will lapse and the intent resumes",
                    extra={"event": "action.executor_error", "intent_id": item.intent_id},
                )
                continue
            reports.append(report)
            if report.outcome in ("deferred", "skipped"):
                self._pause(item)
            else:
                self._paused.pop(item, None)
        self.reports = reports
        return BatchOutcome.ACCEPTED

    def _pause(self, key: IntentKey) -> None:
        """Keep ``key`` out of the next fetches; longer every time in a row."""
        previous = self._paused.get(key)
        pause = _FIRST_LOCAL_PAUSE if previous is None else min(previous[1] * 2, MAX_LOCAL_PAUSE)
        self._paused[key] = (self._clock() + pause, pause)

    async def run_once(self) -> list[ExecutionReport]:
        """Fetch and process one batch (tests, CLIs); returns the pass reports."""
        batch = await self.fetch_batch(None)
        if batch is None:
            self.reports = []
            return []
        await self.process_batch(batch)
        return list(self.reports)
