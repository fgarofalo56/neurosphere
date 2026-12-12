"""Ingest end-to-end profiles (PRP-84 item 5): the 1k and 10k load profiles plus capture-on.

Wraps ``PILOT`` and ``ENTERPRISE`` from ``tests/load/profiles/definitions.py`` (imported, never
edited): the rates, agent counts, durations and users all come from there. This module adds what
the end-to-end run needs on top: ramp stages, the probe rate, the capture-on variant and the
sampling of replicas, partition count and consumer lag. Plain Python: locust is never imported.

Sampling comes from operator-supplied commands run with an argument list (``subprocess`` with
``shell=False``; only the executable name is ever written to evidence, never the arguments) or,
for the partition count on a loopback target, the compose emulator's hub config. A series nobody
supplied a command for is recorded as ``not_sampled`` with a reason. Nothing is estimated.

Command output contracts (stdout, JSON):

* ``--replicas-cmd``: ``{"edge": 2, "workers": {"ingestion": 3, "projections": 1}}``
* ``--lag-cmd``: ``{"total": 1200, "partitions": {"0": 300, "1": 300}}`` (``partitions`` optional)
* ``--partitions-cmd``: ``4`` or ``{"partitions": 4}``
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

from profiles.definitions import ENTERPRISE, PILOT, Profile

from .evidence import NOT_SAMPLED

#: Hosts treated as local. Compared exactly against the parsed hostname (never a substring).
LOOPBACK_HOSTS: Final = frozenset({"127.0.0.1", "::1", "localhost"})
#: The domain the capture policy is enabled for in the capture-on profile (the hot load domain,
#: ``scenarios.RequestPlanner.domain_ids[0]``); every other domain stays without a policy.
LOAD_DOMAIN: Final = "dom-0000"
#: Default domain of the event-to-graph probe: the canonical id the compose stack's
#: ``NS_AGENT_IDENTITY_DISCOVERY_DOMAIN`` defaults to (docker-compose.yml). Not ``LOAD_DOMAIN``,
#: which is a short load-generator label and not a canonical domain id.
PROBE_DOMAIN: Final = "commercial:synthco:sandbox:domain:dom-001"
COMPOSE_HUB_CONFIG: Final = (
    Path(__file__).resolve().parents[3] / "infra" / "compose" / "eventhubs.config.json"
)
COMPOSE_TELEMETRY_HUB: Final = "telemetry"
DEFAULT_PROBE_RATE_PER_SECOND: Final = 0.5
DEFAULT_SAMPLE_INTERVAL_SECONDS: Final = 10.0
COMMAND_TIMEOUT_SECONDS: Final = 30
MEASURED_STAGE: Final = "full"

CAPTURE_SHED_ORDER: Final = (
    "1. capture is shed first: capture_shed is counted and the telemetry event is still "
    "published, without a payload_ref",
    "2. telemetry events keep being accepted and published while capture sheds",
    "3. ingest_overloaded (429, ingest_overloaded_total) behaves exactly as without capture",
)
CAPTURE_ORDER_CAVEAT: Final = (
    "Counter deltas show which of the three behaviours occurred, not their order in time; the "
    "ordering itself is the documented design (docs/runbooks/interaction-audit.md)."
)
CAPTURE_CONTENT_SHAPE: Final = (
    "CloudEvents batch (application/cloudevents-batch+json) on /v1/ingest/events; every event's "
    "data object carries a 'prompt' field ('synthetic load prompt NNNNNN') and a 'response' "
    "field ('synthetic load response NNNNNN'), the fields the edge's capture extractor reads"
)
CAPTURE_CONTENT_CAVEAT: Final = (
    "The capture-on load is the content-bearing scenario tests/load/ingest_e2e/"
    "locustfile_capture.py: " + CAPTURE_CONTENT_SHAPE + ". Three of four requests are the "
    "hot-key scenario (every event in the load domain, the only one with a policy), the fourth "
    "is the skewed scenario (other domains, no policy, nothing captured). All text is "
    "synthetic. Capture only happens if a policy is enabled for the load domain: that is "
    "--capture-setup-cmd (until PRP-108 only the local seed can enable one), and policy_setup "
    "says whether it ran. The evidence records whichever counters were sampled and nothing more."
)


def is_loopback(host: str) -> bool:
    """True only for a parsed hostname that is exactly 127.0.0.1, ::1 or localhost."""
    return urlsplit(host).hostname in LOOPBACK_HOSTS


@dataclass(frozen=True)
class RampStage:
    """One load stage: a fraction of the profile's users for a fraction of its duration."""

    label: str
    user_fraction: float
    duration_fraction: float


@dataclass(frozen=True)
class StageSpec:
    label: str
    users: int
    duration_seconds: int
    #: Locust spawn rate for this stage; None keeps the profiles runner default (all users at once).
    spawn_rate: int | None = None


#: Warm-up and half-rate stages, then the full target rate. Only the ``full`` stage is reported
#: as the throughput and edge-latency result.
DEFAULT_RAMP: Final = (
    RampStage("warm", 0.25, 0.1),
    RampStage("half", 0.5, 0.1),
    RampStage(MEASURED_STAGE, 1.0, 0.8),
)


@dataclass(frozen=True)
class IngestProfile:
    name: str
    base: Profile
    capture_on: bool = False
    ramp: tuple[RampStage, ...] = DEFAULT_RAMP
    probe_rate_per_second: float = DEFAULT_PROBE_RATE_PER_SECOND
    capture_domain: str | None = None
    real_azure_status: str = "OPEN"

    @property
    def target_events_per_second(self) -> float:
        return self.base.sustained_events_per_second

    @property
    def base_name(self) -> str:
        return self.base.name

    def stages(self, duration_seconds: int, users: int) -> list[StageSpec]:
        """Split ``duration_seconds`` and ``users`` over the ramp; the last stage takes the rest."""
        out: list[StageSpec] = []
        left = duration_seconds
        for i, stage in enumerate(self.ramp):
            last = i == len(self.ramp) - 1
            seconds = left if last else max(1, round(duration_seconds * stage.duration_fraction))
            seconds = max(1, min(seconds, left - (len(self.ramp) - 1 - i)))
            out.append(StageSpec(stage.label, max(1, round(users * stage.user_fraction)), seconds))
            left -= seconds
        return out

    def probe_count(self, duration_seconds: int) -> int:
        return max(1, round(duration_seconds * self.probe_rate_per_second))


PILOT_1K: Final = IngestProfile("pilot-1k", PILOT)
ENTERPRISE_10K: Final = IngestProfile("enterprise-10k", ENTERPRISE)
#: Capture-on is the pilot load with a capture policy enabled for ``LOAD_DOMAIN`` only. Real-Azure
#: runs of it stay OPEN (PRP-84 NOT building).
CAPTURE_ON: Final = IngestProfile(
    "capture-on", PILOT, capture_on=True, capture_domain=LOAD_DOMAIN, real_azure_status="OPEN"
)
INGEST_PROFILES: Final[Mapping[str, IngestProfile]] = {
    p.name: p for p in (PILOT_1K, ENTERPRISE_10K, CAPTURE_ON)
}


# -- sampling -----------------------------------------------------------------------------------

#: Runs an argument list and returns stdout; raises on failure. Never a shell string.
RunCommand = Callable[[Sequence[str]], str]


def default_run_command(argv: Sequence[str]) -> str:
    done = subprocess.run(  # no shell: the operator's command is an argument list
        list(argv),
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_SECONDS,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"command exited {done.returncode}")
    return done.stdout


def _non_negative_int(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{what} must be a non-negative integer")
    return value


def parse_replicas(text: str) -> dict[str, Any]:
    raw = json.loads(text)
    workers = raw.get("workers", {})
    if not isinstance(workers, dict):
        raise ValueError("workers must be an object")
    return {
        "edge_replicas": _non_negative_int(raw["edge"], "edge"),
        "workers_per_pool": {str(k): _non_negative_int(v, "pool") for k, v in workers.items()},
    }


def parse_lag(text: str) -> dict[str, Any]:
    raw = json.loads(text)
    out: dict[str, Any] = {"lag_total": _non_negative_int(raw["total"], "total")}
    partitions = raw.get("partitions")
    if partitions is not None:
        out["lag_per_partition"] = {
            str(k): _non_negative_int(v, "partition lag") for k, v in partitions.items()
        }
    return out


def parse_partitions(text: str) -> int:
    raw = json.loads(text)
    value = raw["partitions"] if isinstance(raw, dict) else raw
    count = _non_negative_int(value, "partitions")
    if count < 1:
        raise ValueError("partitions must be at least 1")
    return count


def _not_sampled(reason: str) -> dict[str, Any]:
    return {"status": NOT_SAMPLED, "reason": reason, "samples": []}


def _series(source: str, samples: list[dict[str, Any]], reason_if_failed: str) -> dict[str, Any]:
    if any("error" not in s for s in samples):
        return {"status": "sampled", "source": source, "samples": samples}
    return {"status": "failed", "reason": reason_if_failed, "source": source, "samples": samples}


@dataclass(frozen=True)
class SamplerSpec:
    """Operator-supplied commands (argument lists) and the sampling interval."""

    replicas_cmd: tuple[str, ...] | None = None
    lag_cmd: tuple[str, ...] | None = None
    partitions_cmd: tuple[str, ...] | None = None
    interval_seconds: float = DEFAULT_SAMPLE_INTERVAL_SECONDS


@dataclass
class Sampler:
    """Samples replicas and lag at an interval while the run is live; partitions once."""

    spec: SamplerSpec
    run_command: RunCommand = field(default_factory=lambda: default_run_command)
    clock: Callable[[], float] = field(default_factory=lambda: time.monotonic)
    replicas: list[dict[str, Any]] = field(default_factory=list)
    lag: list[dict[str, Any]] = field(default_factory=list)
    _t0: float | None = None

    def _sample(
        self,
        cmd: tuple[str, ...] | None,
        parse: Callable[[str], dict[str, Any]],
        into: list[dict[str, Any]],
    ) -> None:
        if cmd is None:
            return
        if self._t0 is None:
            self._t0 = self.clock()
        entry: dict[str, Any] = {"offset_seconds": round(self.clock() - self._t0, 3)}
        try:
            entry.update(parse(self.run_command(cmd)))
        except Exception as exc:  # recorded as data (class name only), the run goes on
            entry["error"] = type(exc).__name__
        into.append(entry)

    def sample_once(self) -> None:
        self._sample(self.spec.replicas_cmd, parse_replicas, self.replicas)
        self._sample(self.spec.lag_cmd, parse_lag, self.lag)

    async def run(self, stop: asyncio.Event) -> None:
        """Sample immediately, then every ``interval_seconds`` until ``stop`` is set."""
        if self.spec.replicas_cmd is None and self.spec.lag_cmd is None:
            return
        while True:
            await asyncio.to_thread(self.sample_once)
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.spec.interval_seconds)
                return
            except TimeoutError:
                continue

    def replicas_doc(self) -> dict[str, Any]:
        if self.spec.replicas_cmd is None:
            return _not_sampled("no --replicas-cmd supplied")
        return _series(
            f"operator command: {self.spec.replicas_cmd[0]}",
            self.replicas,
            "every replicas sample failed",
        )

    def lag_doc(self) -> dict[str, Any]:
        if self.spec.lag_cmd is None:
            return _not_sampled(
                "no --lag-cmd supplied (the compose emulator exposes no consumer lag)"
            )
        return _series(
            f"operator command: {self.spec.lag_cmd[0]}", self.lag, "every lag sample failed"
        )

    def partitions_doc(
        self, *, host: str, config_path: Path = COMPOSE_HUB_CONFIG
    ) -> dict[str, Any]:
        """Partition count: the operator command, else the compose hub config on a loopback host."""
        if self.spec.partitions_cmd is not None:
            try:
                value = parse_partitions(self.run_command(self.spec.partitions_cmd))
            except Exception as exc:
                return {
                    "status": "failed",
                    "reason": f"--partitions-cmd failed: {type(exc).__name__}",
                    "source": f"operator command: {self.spec.partitions_cmd[0]}",
                }
            return {
                "status": "sampled",
                "value": value,
                "source": f"operator command: {self.spec.partitions_cmd[0]}",
            }
        if not is_loopback(host):
            return {"status": NOT_SAMPLED, "reason": "no --partitions-cmd supplied"}
        try:
            value = compose_partition_count(config_path)
        except (OSError, ValueError, KeyError):
            return {
                "status": NOT_SAMPLED,
                "reason": "compose hub config unreadable and no --partitions-cmd supplied",
            }
        return {
            "status": "sampled",
            "value": value,
            "source": f"compose emulator hub config ({config_path.name}); loopback host assumed "
            "to be the compose stack",
        }


def compose_partition_count(config_path: Path = COMPOSE_HUB_CONFIG) -> int:
    """Partition count of the compose ``telemetry`` hub, read from the emulator config file."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    for namespace in config["UserConfig"]["NamespaceConfig"]:
        for entity in namespace["Entities"]:
            if entity["Name"] == COMPOSE_TELEMETRY_HUB:
                return int(entity["PartitionCount"])
    raise KeyError(COMPOSE_TELEMETRY_HUB)


# -- capture-on ---------------------------------------------------------------------------------

CAPTURE_COUNTERS: Final = ("captured", "capture_shed", "ingest_overloaded")


def capture_counters(text: str) -> dict[str, int]:
    """Counters from ``--capture-stats-cmd`` stdout: a JSON object with any of CAPTURE_COUNTERS."""
    raw = json.loads(text)
    return {k: _non_negative_int(raw[k], k) for k in CAPTURE_COUNTERS if k in raw}


def capture_section(
    profile: IngestProfile,
    *,
    before: dict[str, int] | None,
    after: dict[str, int] | None,
    policy_setup: str,
    events_accepted: int | None,
    requests_429: int | None,
) -> dict[str, Any] | None:
    """The shed-order record for capture-on runs (None for the other profiles)."""
    if not profile.capture_on:
        return None
    deltas: dict[str, Any]
    if before is None or after is None:
        deltas = {k: NOT_SAMPLED for k in CAPTURE_COUNTERS}
    else:
        deltas = {
            k: after[k] - before[k] if k in before and k in after else NOT_SAMPLED
            for k in CAPTURE_COUNTERS
        }
    shed = deltas["capture_shed"]
    overloaded = deltas["ingest_overloaded"]
    return {
        "capture_policy_domain": profile.capture_domain,
        "capture_policy_scope": "the load domain only; no other domain has a policy",
        "synthetic_content_only": True,
        "load_scenario": "tests/load/ingest_e2e/locustfile_capture.py (content-bearing)",
        "content_shape": CAPTURE_CONTENT_SHAPE,
        "policy_setup": policy_setup,
        "expected_shed_order": list(CAPTURE_SHED_ORDER),
        "counter_deltas": deltas,
        "observed": {
            "capture_shed_counted": None if shed == NOT_SAMPLED else shed > 0,
            "telemetry_accepted": None if events_accepted is None else events_accepted > 0,
            "ingest_overloaded_counted": None if overloaded == NOT_SAMPLED else overloaded > 0,
            "http_429_requests_seen": requests_429,
        },
        "order_caveat": CAPTURE_ORDER_CAVEAT,
        "content_caveat": CAPTURE_CONTENT_CAVEAT,
        "real_azure_status": f"{profile.real_azure_status} (not run; PRP-84 NOT building)",
    }
