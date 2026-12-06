"""Evidence JSON ``ingest-e2e/v1`` for the event-to-graph probe. Plain Python, no locust.

Records what was MEASURED beside the quoted targets; ``meets_target`` is data, never a condition
(the probe does not fail a run for being slow). The schema is versioned by ``schema_version`` and
extensible: the top level accepts additional fields (``extra="allow"``) so later items add
profile, throughput, replica and lag sections without a schema break, and ``extensions`` is the
reserved bag for them. Unknown versions are rejected.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .probe import (
    OBSERVATION_POINTS,
    POINT_CATALOG,
    POINT_MAP,
    ProbeSample,
    p95_with_never_arrived,
    summarize,
)

SCHEMA_VERSION: Final = "ingest-e2e/v1"
PERCENTILE_METHOD: Final = "nearest-rank: rank = max(1, ceil(pct/100 * n)); value = sorted[rank-1]"
TARGET_P95_SECONDS: Final = 5.0
TARGET_QUOTE: Final = (
    "Original PRD 5a: 'End-to-end ingestion latency p95 < 5s under 10k events/sec load' and "
    "section 3: 'Telemetry event-to-graph-update latency (p95) < 5s' "
    "(git show 9fbf5f4c:docs/PRD.md)"
)
PLANNING_TARGETS_QUOTE: Final = (
    "v1.2 docs/PRD.md:50-51: 'pilot 1k agents/1k events per second; enterprise 100k agents/10k "
    "sustained events per second ... Planning targets, to be measured rather than guaranteed'"
)
DEFINITION: Final = (
    "t0 = instant (monotonic client clock) immediately before the marker event POST to the ingest "
    "edge as the dedicated probe producer. t1 per observation point = first instant the point "
    "shows the unique probe agent: catalog_visible = GET catalog entity returns 200 (polled); "
    "map_delta = a delta frame on the realtime WebSocket carries an agent node with its canonical "
    "id. latency = t1 - t0, one sample per (probe, point). A point that does not show the agent "
    "within the timeout is counted as never_arrived and excluded from the percentiles."
)
EXCLUSIONS: Final = (
    "browser rendering: the probe stops at the WebSocket frame and the catalog read",
    "catalog_visible is polled, so it includes up to one catalog poll interval of quantisation",
    "client and server clocks are never compared; only one client monotonic clock is used",
    "probe agents are not deleted: they remain as inert draft catalog entities",
)
CAPTURE_SHED_NOTE: Final = (
    "capture_on only labels the profile; the capture shed-order measurement is not part of this "
    "probe (acceptance criterion 7, item 5/6)"
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TargetDoc(_Model):
    label: str = Field(min_length=1)
    quoted_from: str = Field(min_length=1)
    planning_targets_quoted: str = Field(min_length=1)
    p95_seconds_at_most: float = Field(gt=0)
    asserted: Literal[False] = False


class PointDoc(_Model):
    """One observation point. Percentiles cover arrived samples; None when there are none."""

    samples: int = Field(ge=0)
    never_arrived: int = Field(ge=0)
    p50_seconds: float | None = Field(default=None, ge=0)
    p95_seconds: float | None = Field(default=None, ge=0)
    p99_seconds: float | None = Field(default=None, ge=0)
    max_seconds: float | None = Field(default=None, ge=0)
    meets_target: bool | None = None

    @model_validator(mode="after")
    def _consistent(self) -> PointDoc:
        values = (self.p50_seconds, self.p95_seconds, self.p99_seconds, self.max_seconds)
        if self.samples == 0:
            if any(v is not None for v in values):
                raise ValueError("percentiles must be null when samples is 0")
            return self
        if any(v is None for v in values):
            raise ValueError("percentiles are required when samples > 0")
        p50, p95, p99, top = (float(v) for v in values if v is not None)
        if not p50 <= p95 <= p99 <= top:
            raise ValueError("percentiles must satisfy p50 <= p95 <= p99 <= max")
        return self


class ProbeRunDoc(_Model):
    probes_sent: int = Field(ge=0)
    post_failures: int = Field(ge=0)
    rate_per_second: float = Field(gt=0)
    timeout_seconds: float = Field(gt=0)
    capture_on: bool = False
    capture_note: str = CAPTURE_SHED_NOTE
    agents_removed: Literal[0] = 0
    agent_cleanup_note: str = "probe agents are inert draft entities and are left in the catalog"


class IngestE2EEvidence(BaseModel):
    """Top-level document. Extra fields are allowed so later items extend, never break, v1."""

    model_config = ConfigDict(extra="allow")

    schema_version: Literal["ingest-e2e/v1"]
    definition: str = Field(min_length=1)
    percentile_method: str = Field(min_length=1)
    exclusions: list[str] = Field(min_length=1)
    environment_label: str = Field(min_length=1)
    git_sha: str = Field(min_length=1)
    started_at: str = Field(min_length=1)
    finished_at: str = Field(min_length=1)
    target: TargetDoc
    probe: ProbeRunDoc
    observation_points: dict[str, PointDoc]
    extensions: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _points(self) -> IngestE2EEvidence:
        if set(self.observation_points) != set(OBSERVATION_POINTS):
            raise ValueError(f"observation_points must be exactly {sorted(OBSERVATION_POINTS)}")
        for name, point in self.observation_points.items():
            if (
                point.samples + point.never_arrived
                != self.probe.probes_sent - self.probe.post_failures
            ):
                raise ValueError(f"{name}: samples + never_arrived != probes that were accepted")
        return self


def git_sha() -> str:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else "unknown"


def _point_doc(latencies: Sequence[float | None], target_seconds: float) -> dict[str, Any]:
    stats = summarize(latencies)
    p95 = p95_with_never_arrived(latencies)
    return {
        "samples": stats.samples,
        "never_arrived": stats.never_arrived,
        "p50_seconds": stats.p50_seconds,
        "p95_seconds": stats.p95_seconds,
        "p99_seconds": stats.p99_seconds,
        "max_seconds": stats.max_seconds,
        # never-arrived probes count as infinitely late, so lost probes cannot satisfy the target
        "meets_target": None if p95 is None else p95 <= target_seconds,
    }


def build_evidence(
    samples: Sequence[ProbeSample],
    *,
    environment_label: str,
    rate_per_second: float,
    timeout_seconds: float,
    started_at: datetime,
    finished_at: datetime | None = None,
    capture_on: bool = False,
    target_seconds: float = TARGET_P95_SECONDS,
    sha: str | None = None,
    extensions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The evidence document for one probe run (validated before it is returned)."""
    accepted = [s for s in samples if s.post_status == 202]
    doc: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "definition": DEFINITION,
        "percentile_method": PERCENTILE_METHOD,
        "exclusions": list(EXCLUSIONS),
        "environment_label": environment_label,
        "git_sha": sha or git_sha(),
        "started_at": started_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "finished_at": (finished_at or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target": {
            "label": f"event-to-graph p95 <= {target_seconds:g} s (target, not a guarantee)",
            "quoted_from": TARGET_QUOTE,
            "planning_targets_quoted": PLANNING_TARGETS_QUOTE,
            "p95_seconds_at_most": target_seconds,
            "asserted": False,
        },
        "probe": {
            "probes_sent": len(samples),
            "post_failures": len(samples) - len(accepted),
            "rate_per_second": rate_per_second,
            "timeout_seconds": timeout_seconds,
            "capture_on": capture_on,
        },
        "observation_points": {
            POINT_CATALOG: _point_doc([s.catalog_seconds for s in accepted], target_seconds),
            POINT_MAP: _point_doc([s.map_seconds for s in accepted], target_seconds),
        },
        "extensions": extensions or {},
    }
    return validate_document(doc).model_dump(mode="json")


def validate_document(doc: dict[str, Any]) -> IngestE2EEvidence:
    """Raise ``pydantic.ValidationError`` for a document that is not valid ``ingest-e2e/v1``."""
    return IngestE2EEvidence.model_validate(doc)


def write_evidence(directory: Path, doc: dict[str, Any], *, suffix: str = "") -> Path:
    """Write ``ingest-e2e-<date><suffix>.json`` under ``directory`` (validated first)."""
    validate_document(doc)
    directory.mkdir(parents=True, exist_ok=True)
    date = str(doc["started_at"])[:10]
    path = directory / f"ingest-e2e-{date}{suffix}.json"
    path.write_text(json.dumps(doc, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return path


__all__ = [
    "SCHEMA_VERSION",
    "IngestE2EEvidence",
    "ValidationError",
    "build_evidence",
    "validate_document",
    "write_evidence",
]
