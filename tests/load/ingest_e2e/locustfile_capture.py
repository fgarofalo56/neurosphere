# pyright: reportMissingImports=false, reportMissingModuleSource=false
"""Locust entry point for the capture-on profile (PRP-84 item 5). NEVER imported by pytest or CI.

Same as ``tests/load/profiles/locustfile.py`` (same environment variables, producers, auth,
request shape, tally and evidence) except that every request is a CloudEvents batch whose events
carry synthetic ``prompt`` and ``response`` text (see ``capture_content.py``), so an enabled
capture policy for the load domain has content to capture and, under overload, to shed.

This is the only ingest_e2e module that imports locust, which gevent-monkeypatches the process;
it runs in an isolated subprocess started by ``capture_runner.py``.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from locust import HttpUser, constant_throughput, events, task

# tests/load first on sys.path so ``profiles`` is the load package, not ingest_e2e/profiles.py
# (locust puts this file's directory on sys.path).
_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
sys.path.insert(0, str(_HERE.parent))

from profiles.definitions import resolve_run  # noqa: E402
from profiles.evidence import Tally, build_evidence, write_evidence  # noqa: E402
from profiles.scenarios import RequestPlanner, SyntheticProducer  # noqa: E402

from ingest_e2e.capture_content import CaptureRequestPlanner  # noqa: E402


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value else default


def _int_env(name: str) -> int | None:
    raw = _env(name)
    return int(raw) if raw else None


PLAN = resolve_run(
    _env("NS_LOAD_PROFILE", "pilot") or "pilot",
    host=_env("NS_LOAD_HOST"),
    duration_seconds=_int_env("NS_LOAD_DURATION"),
    users=_int_env("NS_LOAD_USERS"),
    skew_multiple=float(_env("NS_LOAD_SKEW_MULTIPLE") or 0) or None,
    environment_label=_env("NS_LOAD_ENV_LABEL"),
)


def _producers() -> list[SyntheticProducer]:
    raw = _env("NS_LOAD_CREDENTIALS_JSON")
    if not raw:
        raise SystemExit("NS_LOAD_CREDENTIALS_JSON is required (producer credentials, in memory)")
    return [
        SyntheticProducer(
            producer_id=item["producer_id"],
            customer_id=item["customer_id"],
            cloud=item["cloud"],
            sources=tuple(item["sources"]),
            secret=item["secret"],
        )
        for item in json.loads(raw)
    ]


TALLY = Tally()
PLANNER = CaptureRequestPlanner(
    RequestPlanner(
        PLAN.profile,
        _producers(),
        run_id=_env("NS_LOAD_RUN_ID", "run") or "run",
        skew_multiple=PLAN.skew_multiple,
        seed=_int_env("NS_LOAD_SEED") or 0,
    )
)
_STATE: dict[str, float] = {}


class CaptureIngestUser(HttpUser):
    host = PLAN.host
    wait_time = constant_throughput(PLAN.per_user_requests_per_second)

    @task
    def post_batch(self) -> None:
        scenario = PLANNER.next_scenario()
        req = PLANNER.build(scenario)
        headers = {"Authorization": req.producer.authorization, "Content-Type": req.content_type}
        with self.client.post(
            req.path, data=req.body, headers=headers, name=scenario, catch_response=True, timeout=30
        ) as response:
            status = response.status_code or None
            accepted = 0
            rejected: tuple[int, ...] = ()
            error_type: str | None = None
            if status == 202:
                try:
                    body = response.json()
                    accepted = int(body["accepted"])
                    rejected = tuple(int(r["index"]) for r in body.get("rejected", []))
                except (ValueError, KeyError, TypeError):
                    error_type = "bad_202_body"
                    response.failure(error_type)
            else:
                error_type = f"http_{status}" if status else "no_response_connection_or_timeout"
                response.failure(error_type)
            TALLY.record(
                scenario=scenario,
                producer_id=req.producer.producer_id,
                domains=req.domains,
                agents=req.agents,
                status=status,
                accepted=accepted,
                rejected_indexes=rejected,
                error_type=error_type,
            )


@events.test_start.add_listener
def _on_start(environment, **_kwargs) -> None:
    _STATE["t0"] = time.time()
    _STATE["wall"] = time.perf_counter()


@events.quitting.add_listener
def _on_quit(environment, **_kwargs) -> None:
    duration = time.perf_counter() - _STATE.get("wall", time.perf_counter())
    stats = environment.stats

    def pcts(entry) -> dict[str, float | None]:
        if not entry.num_requests:
            return {"p50": None, "p95": None, "p99": None, "max": None}
        return {
            "p50": float(entry.get_response_time_percentile(0.50)),
            "p95": float(entry.get_response_time_percentile(0.95)),
            "p99": float(entry.get_response_time_percentile(0.99)),
            "max": float(entry.max_response_time),
        }

    per_scenario = {name: pcts(entry) for (name, _method), entry in stats.entries.items()}
    notes = json.loads(_env("NS_LOAD_NOTES_JSON", "{}") or "{}")
    doc = build_evidence(
        PLAN,
        TALLY,
        duration_seconds=duration,
        latency_ms=pcts(stats.total),
        per_scenario_latency_ms=per_scenario,
        method=_env("NS_LOAD_METHOD", "locust headless via tests/load/ingest_e2e") or "",
        environment_notes=notes,
        started_at=datetime.fromtimestamp(_STATE.get("t0", time.time()), UTC),
    )
    path = write_evidence(
        Path(_env("NS_LOAD_EVIDENCE_DIR", "temp/load") or "temp/load"),
        doc,
        suffix=_env("NS_LOAD_EVIDENCE_SUFFIX", "") or "",
    )
    print(f"evidence: {path}")
    environment.process_exit_code = 0  # pass/fail is in the evidence, not the exit code
