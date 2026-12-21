"""Leaf definitions shared by ``jobs`` and ``jobs_cosmos`` (imports neither, so no import cycle)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from neurosphere_core.audit.builders import AuditContext
from neurosphere_core.lifecycle.models import JobStatus, LifecycleOutcome, LifecycleRequest

__all__ = ["JobState", "LifecycleJob", "job_checkpoint"]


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

    @property
    def dedupe_key(self) -> str:
        """Job-level key: the engine's request key plus the requested run kind (PRP-83).

        A real request and a dry-run of the same target are different jobs, so a real delete can
        never be swallowed by a pending dry run. Jobs stored before this change carry the old key
        (no run-kind suffix) and never match a new one.
        """
        return f"{self.request.dedupe_key}|dry_run={'1' if self.dry_run else '0'}"


def job_checkpoint(job: LifecycleJob) -> str:
    """Sortable claim key: submission time then id."""
    stamp = job.submitted_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")
    return f"job|{stamp}|{job.job_id}"


def _state_for(outcome: LifecycleOutcome) -> JobState:
    return JobState.QUEUED if outcome.status is JobStatus.QUEUED else JobState.DONE
