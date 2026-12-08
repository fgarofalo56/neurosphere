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


#: Item 5 additions (all optional so item-4 documents stay valid ``ingest-e2e/v1``).
E2E_TARGET_EVENTS_PER_SECOND: Final = 10_000.0
#: ``services/api/neurosphere_api/realtime/source.py:54``; a test pins this to the real constant.
MAX_DELTA_SUBJECT_NODES_CITED: Final = 50
DELTA_NODE_CAP_NOTE: Final = (
    "Delta frames on the realtime WebSocket carry only the newest MAX_DELTA_SUBJECT_NODES "
    f"({MAX_DELTA_SUBJECT_NODES_CITED}) agent and model nodes per frame "
    "(services/api/neurosphere_api/realtime/source.py, MAX_DELTA_SUBJECT_NODES). Under load many "
    "agents are active at once, so a probe agent can be pushed out of the cap and the map_delta "
    "point can under-count (report more never_arrived and later arrivals than the platform "
    "produced). Treat map_delta as a lower bound on arrivals under load; catalog_visible is not "
    "subject to this cap."
)
NOT_SAMPLED: Final = "not_sampled"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SeriesDoc(_Model):
    """A sampled series (replicas, lag, partitions). ``not_sampled`` is data, never a guess."""

    status: Literal["sampled", "not_sampled", "failed"]
    reason: str | None = None
    source: str | None = None
    samples: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> SeriesDoc:
        if self.status != "sampled" and any("error" not in s for s in self.samples):
            raise ValueError("only a sampled series may hold values")
        if self.status == "not_sampled" and not self.reason:
            raise ValueError("not_sampled needs a reason")
        return self


class PartitionDoc(_Model):
    status: Literal["sampled", "not_sampled", "failed"]
    value: int | None = Field(default=None, ge=1)
    source: str | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> PartitionDoc:
        if (self.status == "sampled") != (self.value is not None):
            raise ValueError("a value is present exactly when the status is sampled")
        return self


class ScalingDoc(_Model):
    replicas: SeriesDoc
    partition_count: PartitionDoc
    consumer_lag: SeriesDoc
    sampling_note: str = (
        "Samples come from operator-supplied commands or the compose emulator config; a series "
        "nobody supplied a command for is not_sampled, never estimated."
    )


class ThroughputDoc(_Model):
    status: Literal["measured", "not_measured"]
    measured_stage: str | None = None
    duration_seconds: float | None = Field(default=None, ge=0)
    achieved_events_per_second: float | None = Field(default=None, ge=0)
    events_accepted: int | None = Field(default=None, ge=0)
    requests_total: int | None = Field(default=None, ge=0)
    requests_429: int | None = Field(default=None, ge=0)
    requests_error: int | None = Field(default=None, ge=0)
    events_rejected_by_edge: int | None = Field(default=None, ge=0)
    error_counts_by_type: dict[str, int] = Field(default_factory=dict)
    units_note: str = (
        "events_accepted counts events; requests_* count HTTP requests (one request carries a "
        "batch). requests_429 mixes rate_limited and ingest_overloaded unless the capture stats "
        "command separated them."
    )
    stages: list[dict[str, Any]] = Field(default_factory=list)


class EdgeLatencyDoc(_Model):
    status: Literal["measured", "not_measured"]
    p50_ms: float | None = Field(default=None, ge=0)
    p95_ms: float | None = Field(default=None, ge=0)
    p99_ms: float | None = Field(default=None, ge=0)
    source: str = "locust stats of the measured stage (per POST request)"


class TargetRow(_Model):
    metric: str = Field(min_length=1)
    target_value: float
    target_quoted: str = Field(min_length=1)
    measured: float | None = None
    meets_target: bool | None = None
    applies_at_events_per_second: float | None = None
    applicable_to_this_run: bool
    asserted: Literal[False] = False


class ProbeFeedDoc(_Model):
    """Health of the map WebSocket feed: a dead feed must be visible, not only never_arrived."""

    connected: bool
    failure: str | None = None


class ProfileDoc(_Model):
    name: str = Field(min_length=1)
    base_profile: str = Field(min_length=1)
    target_events_per_second: float = Field(gt=0)
    duration_seconds: int = Field(gt=0)
    users: int = Field(gt=0)
    ramp_stages: list[dict[str, Any]] = Field(default_factory=list)
    probe_rate_per_second: float = Field(gt=0)
    capture_on: bool = False
    real_azure_status: str = "OPEN"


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
    #: Catalog reads that failed transiently (network, 5xx), summed over probes.
    catalog_errors: int = Field(default=0, ge=0)
    #: Real catalog denials (401, or 403 other than target_unresolved) by reason, summed.
    catalog_errors_by_reason: dict[str, int] = Field(default_factory=dict)
    #: Probes that gave up on the catalog after consecutive real denials.
    catalog_aborted_probes: int = Field(default=0, ge=0)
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
    # Item 5 sections: optional, typed when present. ``profile`` stays free-form so documents that
    # only carry a label (item-4 era) remain valid; the runner writes a ProfileDoc-shaped dict.
    profile: dict[str, Any] | None = None
    throughput: ThroughputDoc | None = None
    edge_latency_ms: EdgeLatencyDoc | None = None
    scaling: ScalingDoc | None = None
    measured_vs_target: list[TargetRow] | None = None
    probe_feed: ProbeFeedDoc | None = None
    capture: dict[str, Any] | None = None
    notes: list[str] = Field(default_factory=list)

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


def _sum_denials(samples: Sequence[ProbeSample]) -> dict[str, int]:
    out: dict[str, int] = {}
    for sample in samples:
        for reason, count in sample.catalog_denials.items():
            out[reason] = out.get(reason, 0) + count
    return out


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
    sections: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The evidence document for one probe run (validated before it is returned).

    ``sections`` are the item-5 top-level sections (profile, throughput, scaling, ...).
    """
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
            "catalog_errors": sum(s.catalog_errors for s in samples),
            "catalog_errors_by_reason": _sum_denials(samples),
            "catalog_aborted_probes": sum(1 for s in samples if s.catalog_aborted),
        },
        "observation_points": {
            POINT_CATALOG: _point_doc([s.catalog_seconds for s in accepted], target_seconds),
            POINT_MAP: _point_doc([s.map_seconds for s in accepted], target_seconds),
        },
        "extensions": extensions or {},
    }
    if sections:
        doc.update(sections)
    return validate_document(doc).model_dump(mode="json")


def locust_stage_summary(locust_doc: dict[str, Any] | None) -> dict[str, Any]:
    """Numbers of one locust stage taken from its own evidence JSON; None when it never wrote one.

    Nothing is derived or estimated: a missing document is ``not_measured``.
    """
    if locust_doc is None:
        return {"status": "not_measured"}
    measured = locust_doc.get("measured", {})
    errors: dict[str, int] = dict(measured.get("error_counts_by_type", {}))
    latency = measured.get("latency_ms") or {}
    return {
        "status": "measured",
        "duration_seconds": measured.get("duration_seconds"),
        "achieved_events_per_second": measured.get("achieved_events_per_second"),
        "events_accepted": measured.get("events_accepted"),
        "requests_total": measured.get("requests"),
        "requests_429": errors.get("http_429", 0),
        "requests_error": sum(
            n for k, n in errors.items() if k not in ("http_429", "events_rejected_by_edge")
        ),
        "events_rejected_by_edge": measured.get("events_rejected_by_edge"),
        "error_counts_by_type": errors,
        "latency_ms": {k: latency.get(k) for k in ("p50", "p95", "p99")},
    }


def throughput_and_latency(
    stages: Sequence[dict[str, Any]], measured_stage: str | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Top-level throughput and edge-latency sections from the per-stage summaries.

    Locust percentiles cannot be merged across stages, so the sections report the one named
    ``measured_stage`` (the full-rate stage); every stage stays listed under ``stages``.
    """
    chosen = next(
        (s for s in stages if s.get("label") == measured_stage and s["status"] == "measured"),
        None,
    )
    if chosen is None:
        return (
            {"status": "not_measured", "stages": list(stages)},
            {"status": "not_measured"},
        )
    latency = chosen["latency_ms"]
    throughput = {
        "status": "measured",
        "measured_stage": measured_stage,
        **{
            k: chosen[k]
            for k in (
                "duration_seconds",
                "achieved_events_per_second",
                "events_accepted",
                "requests_total",
                "requests_429",
                "requests_error",
                "events_rejected_by_edge",
                "error_counts_by_type",
            )
        },
        "stages": list(stages),
    }
    edge = {
        "status": "measured",
        "p50_ms": latency["p50"],
        "p95_ms": latency["p95"],
        "p99_ms": latency["p99"],
    }
    return throughput, edge


def targets_table(
    *,
    target_events_per_second: float,
    achieved_events_per_second: float | None,
    observation_points: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Measured-versus-target rows. ``meets_target`` is data; no threshold is tuned to a result.

    The 5 s end-to-end bar is quoted at 10k events/s, so on a lower-rate profile the e2e rows are
    marked ``applicable_to_this_run: false`` (they are still reported, never hidden).
    """
    rows: list[dict[str, Any]] = [
        {
            "metric": "achieved_events_per_second",
            "target_value": target_events_per_second,
            "target_quoted": PLANNING_TARGETS_QUOTE,
            "measured": achieved_events_per_second,
            "meets_target": (
                None
                if achieved_events_per_second is None
                else achieved_events_per_second >= target_events_per_second
            ),
            "applies_at_events_per_second": target_events_per_second,
            "applicable_to_this_run": True,
            "asserted": False,
        }
    ]
    for name in OBSERVATION_POINTS:
        point = observation_points[name]
        rows.append(
            {
                "metric": f"e2e_p95_seconds:{name}",
                "target_value": TARGET_P95_SECONDS,
                "target_quoted": TARGET_QUOTE,
                "measured": point["p95_seconds"],
                "meets_target": point["meets_target"],
                "applies_at_events_per_second": E2E_TARGET_EVENTS_PER_SECOND,
                "applicable_to_this_run": target_events_per_second >= E2E_TARGET_EVENTS_PER_SECOND,
                "asserted": False,
            }
        )
    return rows


def validate_document(doc: dict[str, Any]) -> IngestE2EEvidence:
    """Raise ``pydantic.ValidationError`` for a document that is not valid ``ingest-e2e/v1``."""
    return IngestE2EEvidence.model_validate(doc)


def slugify(text: str | None, *, max_length: int = 40) -> str:
    """Lowercase ``a-z0-9`` words joined by single hyphens (empty when none are usable)."""
    cleaned = "".join(c if c.isascii() and c.isalnum() else "-" for c in (text or "").lower())
    return "-".join(part for part in cleaned.split("-") if part)[:max_length].strip("-")


def reserve_path(directory: Path, stem: str) -> Path:
    """Atomically create an empty ``<stem>.json`` (or ``<stem>-2.json`` ...) and return its path.

    Never overwrites: exclusive creation fails when the name is taken, so the next number is tried.
    """
    directory.mkdir(parents=True, exist_ok=True)
    for number in range(1, 1000):
        path = directory / (f"{stem}.json" if number == 1 else f"{stem}-{number}.json")
        try:
            with path.open("x", encoding="utf-8"):
                pass
        except FileExistsError:
            continue
        return path
    raise FileExistsError(f"no free evidence file name for {stem} in {directory}")


def write_evidence(
    directory: Path, doc: dict[str, Any], *, suffix: str = "", path: Path | None = None
) -> Path:
    """Write ``ingest-e2e-<date><suffix>.json`` under ``directory`` (validated first).

    ``path`` writes to a name reserved earlier with ``reserve_path`` instead.
    """
    validate_document(doc)
    directory.mkdir(parents=True, exist_ok=True)
    date = str(doc["started_at"])[:10]
    path = path or directory / f"ingest-e2e-{date}{suffix}.json"
    path.write_text(json.dumps(doc, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return path


__all__ = [
    "DELTA_NODE_CAP_NOTE",
    "MAX_DELTA_SUBJECT_NODES_CITED",
    "NOT_SAMPLED",
    "SCHEMA_VERSION",
    "IngestE2EEvidence",
    "ValidationError",
    "build_evidence",
    "locust_stage_summary",
    "reserve_path",
    "slugify",
    "targets_table",
    "throughput_and_latency",
    "validate_document",
    "write_evidence",
]
