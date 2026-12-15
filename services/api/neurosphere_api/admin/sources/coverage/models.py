"""Response models of the coverage route (PRP-117 item 4).

These live in the API package on purpose: a model shared with another package renames
``openapi.json`` components. Unknown is ``None``, never 0. There is deliberately no member for the
resume watermark, the lease or any credential, URL or vendor body.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["MAX_ENTRIES", "CoverageEntry", "CoveragePage", "CoverageState"]

#: Hard bound of the answer (every installed descriptor plus every stored status, sorted).
MAX_ENTRIES: Final = 200

CoverageState = Literal[
    "healthy",
    "degraded",
    "rate_limited",
    "failing",
    "not_built",
    "idle",
    "not_configured",
    "awaiting_first_run",
    "disabled",
    "stale",
]


class CoverageEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connector_kind: str
    display_name: str
    #: The stored configuration this row belongs to; ``None`` when none exists.
    config_id: str | None
    #: ``not_configured`` / ``not_built``: an installed connector with no config.
    #: ``awaiting_first_run``: an active config the worker has not run yet. ``disabled``: the
    #: config is switched off. ``stale``: the last run is older than the allowed age.
    state: CoverageState
    reason: str | None
    #: The descriptor's static one-line reason when the connector is not built.
    not_built_reason: str | None
    coverage_expected: int | None = Field(ge=0)
    coverage_answered: int | None = Field(ge=0)
    freshness_lag_ms: int | None = Field(ge=0)
    last_run_at: datetime | None
    last_success_at: datetime | None
    verification_file: str | None


class CoveragePage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[CoverageEntry]
    truncated: bool
