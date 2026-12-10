"""Requested lifecycle jobs: the API persists them, the worker claims and records outcomes.

Job documents live in the existing ``lifecycle_requests`` container (partition key
``/customer_id``) beside the engine's blocked-request queue, marked by a ``job_state`` field.
The queue's ``pending()`` skips any document carrying ``job_state``; job documents use ids
prefixed ``job:`` before hashing, so they can never collide with a queued request id.

A job holds the request, the server-derived audit context (so the worker audits with the
requesting principal's identity, not its own) and, once run, the engine's outcome (metadata
only, never a record body).

States: ``pending`` (not yet picked up), ``queued`` (the engine deferred it, for example behind a
legal hold, and ``process_queue`` will run it later), ``done`` (a final outcome is recorded).
"""

from __future__ import annotations

import builtins
import importlib
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from neurosphere_core.audit.builders import AuditContext
from neurosphere_core.lifecycle.models import JobStatus, LifecycleOutcome, LifecycleRequest

__all__ = [
    "CosmosJobStore",
    "InMemoryJobStore",
    "JobState",
    "JobStore",
    "LifecycleJob",
    "job_checkpoint",
]


class JobState(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    DONE = "done"


class LifecycleJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request: LifecycleRequest
    ctx: AuditContext
    #: Requested dry-run. A job can only make a run safer; it never overrides the engine mode.
    dry_run: bool = False
    #: Server-derived principal pseudonym of the requester (never client-supplied).
    requested_by: str
    submitted_at: datetime
    state: JobState = JobState.PENDING
    outcome: LifecycleOutcome | None = None
    updated_at: datetime | None = None

    @property
    def job_id(self) -> str:
        return self.request.request_id


def job_checkpoint(job: LifecycleJob) -> str:
    """Sortable claim key: submission time then id."""
    stamp = job.submitted_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")
    return f"job|{stamp}|{job.job_id}"


def _state_for(outcome: LifecycleOutcome) -> JobState:
    return JobState.QUEUED if outcome.status is JobStatus.QUEUED else JobState.DONE


@runtime_checkable
class JobStore(Protocol):
    async def submit(self, job: LifecycleJob) -> tuple[LifecycleJob, bool]:
        """Persist ``job``. When an equal request is already pending or queued, return that job
        and ``False`` instead of creating a duplicate."""
        ...

    async def get(self, job_id: str) -> LifecycleJob | None: ...

    async def list(self, *, limit: int = 50) -> builtins.list[LifecycleJob]:
        """Most recent jobs first, bounded."""
        ...

    async def claim(self, checkpoint: str | None, limit: int) -> builtins.list[LifecycleJob]:
        """Pending jobs after ``checkpoint`` in submission order."""
        ...

    async def record_outcome(self, job_id: str, outcome: LifecycleOutcome) -> bool:
        """Attach ``outcome`` to the job; ``False`` when no such job exists (a sweep outcome)."""
        ...

    async def depth(self) -> int:
        """Jobs not yet final (pending or queued)."""
        ...


class InMemoryJobStore:
    def __init__(self, *, clock: Any = None) -> None:
        self._jobs: dict[str, LifecycleJob] = {}
        self._clock = clock or (lambda: datetime.now(UTC))

    async def submit(self, job: LifecycleJob) -> tuple[LifecycleJob, bool]:
        key = job.request.dedupe_key
        for existing in self._jobs.values():
            if existing.state is not JobState.DONE and existing.request.dedupe_key == key:
                return existing, False
        self._jobs[job.job_id] = job
        return job, True

    async def get(self, job_id: str) -> LifecycleJob | None:
        return self._jobs.get(job_id)

    async def list(self, *, limit: int = 50) -> builtins.list[LifecycleJob]:
        ordered = sorted(self._jobs.values(), key=job_checkpoint, reverse=True)
        return ordered[:limit]

    async def claim(self, checkpoint: str | None, limit: int) -> builtins.list[LifecycleJob]:
        ordered = sorted(
            (j for j in self._jobs.values() if j.state is JobState.PENDING), key=job_checkpoint
        )
        if checkpoint:
            ordered = [j for j in ordered if job_checkpoint(j) > checkpoint]
        return ordered[:limit]

    async def record_outcome(self, job_id: str, outcome: LifecycleOutcome) -> bool:
        job = self._jobs.get(job_id)
        if job is None:
            return False
        self._jobs[job_id] = job.model_copy(
            update={"outcome": outcome, "state": _state_for(outcome), "updated_at": self._clock()}
        )
        return True

    async def depth(self) -> int:
        return sum(1 for j in self._jobs.values() if j.state is not JobState.DONE)


if TYPE_CHECKING:
    from neurosphere_core.lifecycle.jobs_cosmos import CosmosJobStore

_MOVED: Final = frozenset({"CosmosJobStore"})


def __getattr__(name: str) -> Any:
    """PEP 562 shim: the moved implementation loads on first access (PRP-87 item 6)."""
    if name in _MOVED:
        return getattr(importlib.import_module(__name__ + "_cosmos"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
