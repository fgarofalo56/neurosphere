"""Estate connector status and lease documents (PRP-117, clarifications 4 and 15).

Both document types live in ONE container, ``connector_status``, partitioned by ``/customer_id``:
``status:<config_id>`` (what a connector covered and how fresh it is) and ``lease:<config_id>``
(which runner replica owns the config right now). Unknown coverage and lag are ``None``, never 0.
``reason`` is a stable machine code; no exception text, URL or vendor body is ever stored here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "CODE_PATTERN",
    "SCHEMA_VERSION",
    "STATUS_STATES",
    "ConnectorLease",
    "ConnectorState",
    "ConnectorStatus",
    "lease_doc_id",
    "status_doc_id",
]

SCHEMA_VERSION: Final = "1.0.0"
CODE_PATTERN: Final = r"^[a-z][a-z0-9_]{0,63}$"
_ID: Final = r"^[a-z0-9][a-z0-9._-]{0,127}$"

ConnectorState = Literal["healthy", "degraded", "rate_limited", "failing", "not_built", "idle"]
STATUS_STATES: Final[tuple[str, ...]] = (
    "healthy",
    "degraded",
    "rate_limited",
    "failing",
    "not_built",
    "idle",
)


def status_doc_id(config_id: str) -> str:
    return f"status:{config_id}"


def lease_doc_id(config_id: str) -> str:
    return f"lease:{config_id}"


class ConnectorStatus(BaseModel):
    """One status document per connector config."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = SCHEMA_VERSION
    customer_id: str = Field(pattern=r"^[a-z0-9._-]+$", max_length=128)
    cloud: Literal["commercial", "government"]
    config_id: str = Field(pattern=_ID)
    connector_kind: str = Field(pattern=CODE_PATTERN)
    display_name: str = Field(min_length=1, max_length=80)
    state: ConnectorState
    reason: str | None = Field(default=None, pattern=CODE_PATTERN)
    #: The descriptor's static one-line reason (never exception text); set for ``not_built``.
    not_built_reason: str | None = Field(default=None, max_length=200)
    coverage_expected: int | None = Field(default=None, ge=0)
    coverage_answered: int | None = Field(default=None, ge=0)
    coverage_partial: bool | None = None
    freshness_lag_ms: int | None = Field(default=None, ge=0)
    #: Reported freshness only (what the connector says its data is current to).
    freshness_watermark: datetime | None = None
    #: The run's resume point: becomes the next run's ``since``. Set only from
    #: ``RunResult.watermark`` of a run whose events were flushed; carried forward otherwise.
    resume_watermark: datetime | None = None
    last_run_at: datetime | None = None
    last_success_at: datetime | None = None
    consecutive_failures: int = Field(default=0, ge=0)
    verification_file: str = Field(max_length=200)
    updated_at: datetime

    @property
    def doc_id(self) -> str:
        return status_doc_id(self.config_id)


class ConnectorLease(BaseModel):
    """The lease document of one config. ``etag`` changes on every write."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = SCHEMA_VERSION
    customer_id: str = Field(pattern=r"^[a-z0-9._-]+$", max_length=128)
    config_id: str = Field(pattern=_ID)
    holder: str = Field(min_length=1, max_length=128)
    acquired_at: datetime
    expires_at: datetime
    etag: str = Field(min_length=1, max_length=256)

    @property
    def doc_id(self) -> str:
        return lease_doc_id(self.config_id)
