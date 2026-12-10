"""Cosmos implementation of the lifecycle job store (PRP-87 item 6 split from jobs)."""

from __future__ import annotations

import builtins
import hashlib
from datetime import UTC, datetime
from typing import Any, Final

from azure.cosmos.aio import ContainerProxy, CosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from pydantic import ValidationError

from neurosphere_core.lifecycle.cosmos import (
    DEFAULT_REQUEST_CONTAINER,
    _invalid,  # pyright: ignore[reportPrivateUsage]
    _raise_mapped,  # pyright: ignore[reportPrivateUsage]
    _select,  # pyright: ignore[reportPrivateUsage]
)
from neurosphere_core.lifecycle.jobs_common import (
    JobState,
    LifecycleJob,
    _state_for,  # pyright: ignore[reportPrivateUsage]
    job_checkpoint,
)
from neurosphere_core.lifecycle.models import LifecycleOutcome

_JOB_FIELDS: Final = frozenset({"id", "customer_id", "job_state", "queued_key", "dedupe_key"})


def _doc_id(job_id: str) -> str:
    return hashlib.sha256(f"job:{job_id}".encode()).hexdigest()


def _from_row(row: Any) -> LifecycleJob:
    body = {k: v for k, v in row.items() if not k.startswith("_") and k not in _JOB_FIELDS}
    try:
        return LifecycleJob.model_validate(body)
    except ValidationError as exc:
        raise _invalid(exc) from exc


class CosmosJobStore:
    """:class:`JobStore` for one customer over the ``lifecycle_requests`` container."""

    def __init__(self, container: ContainerProxy, *, customer_id: str) -> None:
        self._container = container
        self._customer = customer_id

    @classmethod
    def from_client(
        cls,
        client: CosmosClient,
        *,
        database: str,
        customer_id: str,
        container: str = DEFAULT_REQUEST_CONTAINER,
    ) -> CosmosJobStore:
        return cls(
            client.get_database_client(database).get_container_client(container),
            customer_id=customer_id,
        )

    def _body(self, job: LifecycleJob) -> dict[str, Any]:
        return {
            **job.model_dump(mode="json"),
            "id": _doc_id(job.job_id),
            "customer_id": self._customer,
            "job_state": job.state.value,
            # Present so the queue's ordered query stays valid; the queue skips job documents.
            "queued_key": job_checkpoint(job),
            "dedupe_key": job.request.dedupe_key,
        }

    async def submit(self, job: LifecycleJob) -> tuple[LifecycleJob, bool]:
        for state in (JobState.PENDING, JobState.QUEUED):
            rows = await _select(
                self._container,
                "SELECT * FROM c WHERE c.customer_id = @customer AND c.dedupe_key = @key "
                "AND c.job_state = @state",
                [
                    {"name": "@customer", "value": self._customer},
                    {"name": "@key", "value": job.request.dedupe_key},
                    {"name": "@state", "value": state.value},
                ],
                self._customer,
            )
            if rows:
                return _from_row(rows[0]), False
        try:
            await self._container.upsert_item(body=self._body(job))
        except Exception as exc:
            _raise_mapped(exc)
        return job, True

    async def get(self, job_id: str) -> LifecycleJob | None:
        try:
            row = await self._container.read_item(
                item=_doc_id(job_id), partition_key=self._customer
            )
        except CosmosResourceNotFoundError:
            return None
        except Exception as exc:
            _raise_mapped(exc)
        return _from_row(row)

    async def list(self, *, limit: int = 50) -> builtins.list[LifecycleJob]:
        rows = await _select(
            self._container,
            "SELECT TOP @n * FROM c WHERE c.customer_id = @customer AND IS_DEFINED(c.job_state) "
            "ORDER BY c.queued_key DESC",
            [
                {"name": "@n", "value": max(1, limit)},
                {"name": "@customer", "value": self._customer},
            ],
            self._customer,
        )
        return [_from_row(r) for r in rows]

    async def claim(self, checkpoint: str | None, limit: int) -> builtins.list[LifecycleJob]:
        rows = await _select(
            self._container,
            "SELECT TOP @n * FROM c WHERE c.customer_id = @customer AND c.job_state = @state "
            "AND c.queued_key > @after ORDER BY c.queued_key ASC",
            [
                {"name": "@n", "value": max(1, limit)},
                {"name": "@customer", "value": self._customer},
                {"name": "@state", "value": JobState.PENDING.value},
                {"name": "@after", "value": checkpoint or ""},
            ],
            self._customer,
        )
        return [_from_row(r) for r in rows]

    async def record_outcome(self, job_id: str, outcome: LifecycleOutcome) -> bool:
        job = await self.get(job_id)
        if job is None:
            return False
        updated = job.model_copy(
            update={
                "outcome": outcome,
                "state": _state_for(outcome),
                "updated_at": datetime.now(UTC),
            }
        )
        try:
            await self._container.upsert_item(body=self._body(updated))
        except Exception as exc:
            _raise_mapped(exc)
        return True

    async def depth(self) -> int:
        count = 0
        for state in (JobState.PENDING, JobState.QUEUED):
            rows = await _select(
                self._container,
                "SELECT c.id FROM c WHERE c.customer_id = @customer AND c.job_state = @state",
                [
                    {"name": "@customer", "value": self._customer},
                    {"name": "@state", "value": state.value},
                ],
                self._customer,
            )
            count += len(rows)
        return count
