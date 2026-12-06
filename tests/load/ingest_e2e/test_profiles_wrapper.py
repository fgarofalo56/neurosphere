"""The ingest e2e profile wrapper: values from definitions, capture-on, sampling fallbacks."""

from __future__ import annotations

import asyncio
import json
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from profiles.definitions import ENTERPRISE, PILOT, PROFILES, resolve_run

from .evidence import (
    NOT_SAMPLED,
    PartitionDoc,
    SeriesDoc,
    build_evidence,
    validate_document,
)
from .probe import ProbeSample
from .profiles import (
    CAPTURE_ON,
    COMPOSE_HUB_CONFIG,
    ENTERPRISE_10K,
    INGEST_PROFILES,
    LOAD_DOMAIN,
    PILOT_1K,
    Sampler,
    SamplerSpec,
    capture_counters,
    capture_section,
    compose_partition_count,
    default_run_command,
)
from .run_ingest_e2e import assemble_sections

T0 = datetime(2026, 12, 6, 10, 0, 0, tzinfo=UTC)


def test_names_and_bases_come_from_definitions() -> None:
    assert sorted(INGEST_PROFILES) == ["capture-on", "enterprise-10k", "pilot-1k"]
    assert PILOT_1K.base is PILOT and ENTERPRISE_10K.base is ENTERPRISE
    assert PROFILES["pilot"] is PILOT  # definitions.py is imported, not copied or edited
    assert PILOT_1K.target_events_per_second == PILOT.sustained_events_per_second == 1_000.0
    assert ENTERPRISE_10K.target_events_per_second == 10_000.0
    assert ENTERPRISE_10K.base.agents == 100_000


def test_stages_split_the_profile_duration_and_users() -> None:
    stages = PILOT_1K.stages(PILOT.default_duration_seconds, PILOT.default_users)
    assert [s.label for s in stages] == ["warm", "half", "full"]
    assert sum(s.duration_seconds for s in stages) == PILOT.default_duration_seconds
    assert [s.users for s in stages] == [25, 50, 100]
    assert stages[-1].users == PILOT.default_users


def test_stages_never_exceed_a_short_duration() -> None:
    stages = PILOT_1K.stages(3, 4)
    assert sum(s.duration_seconds for s in stages) == 3
    assert all(s.duration_seconds >= 1 and s.users >= 1 for s in stages)


def test_each_stage_resolves_to_a_valid_run_plan() -> None:
    stage = PILOT_1K.stages(60, 100)[0]
    plan = resolve_run(
        "pilot",
        host="http://127.0.0.1:8000",
        duration_seconds=stage.duration_seconds,
        users=stage.users,
    )
    assert plan.users == 25 and plan.duration_seconds == stage.duration_seconds


def test_probe_count_follows_duration_and_rate() -> None:
    assert PILOT_1K.probe_count(60) == 30
    assert PILOT_1K.probe_count(1) == 1


def test_capture_on_is_the_pilot_load_with_a_one_domain_policy() -> None:
    assert CAPTURE_ON.capture_on is True and CAPTURE_ON.base is PILOT
    assert CAPTURE_ON.capture_domain == LOAD_DOMAIN == "dom-0000"
    assert not PILOT_1K.capture_on and not ENTERPRISE_10K.capture_on
    assert CAPTURE_ON.real_azure_status == "OPEN"


def test_capture_section_records_counters_and_the_shed_order() -> None:
    section = capture_section(
        CAPTURE_ON,
        before={"captured": 0, "capture_shed": 0, "ingest_overloaded": 0},
        after={"captured": 40, "capture_shed": 12, "ingest_overloaded": 3},
        policy_setup="operator command succeeded: seed",
        events_accepted=900,
        requests_429=3,
    )
    assert section is not None
    assert section["capture_policy_domain"] == LOAD_DOMAIN
    assert section["synthetic_content_only"] is True
    assert section["counter_deltas"] == {"captured": 40, "capture_shed": 12, "ingest_overloaded": 3}
    assert section["observed"]["capture_shed_counted"] is True
    assert "capture is shed first" in section["expected_shed_order"][0]
    assert "OPEN" in section["real_azure_status"]
    assert "payload_ref" in section["expected_shed_order"][0]


def test_capture_section_without_stats_is_not_sampled() -> None:
    section = capture_section(
        CAPTURE_ON,
        before=None,
        after=None,
        policy_setup="not confirmed",
        events_accepted=None,
        requests_429=None,
    )
    assert section is not None
    assert set(section["counter_deltas"].values()) == {NOT_SAMPLED}
    assert section["observed"]["capture_shed_counted"] is None
    assert (
        capture_section(
            PILOT_1K, before=None, after=None, policy_setup="x", events_accepted=1, requests_429=0
        )
        is None
    )


def test_capture_counters_parse_and_reject_bad_values() -> None:
    assert capture_counters('{"captured": 2, "capture_shed": 1, "other": 9}') == {
        "captured": 2,
        "capture_shed": 1,
    }
    with pytest.raises(ValueError):
        capture_counters('{"capture_shed": -1}')


# -- sampling -----------------------------------------------------------------------------------


def test_nothing_supplied_is_not_sampled_never_invented() -> None:
    sampler = Sampler(SamplerSpec())
    sampler.sample_once()
    replicas, lag = sampler.replicas_doc(), sampler.lag_doc()
    for doc in (replicas, lag):
        assert doc["status"] == NOT_SAMPLED and doc["samples"] == [] and doc["reason"]
        SeriesDoc.model_validate(doc)
    partitions = sampler.partitions_doc(host="https://example.invalid")
    assert partitions["status"] == NOT_SAMPLED and "value" not in partitions
    PartitionDoc.model_validate(partitions)


def test_compose_hub_config_gives_the_partition_count_on_loopback() -> None:
    assert compose_partition_count(COMPOSE_HUB_CONFIG) == 4
    doc = Sampler(SamplerSpec()).partitions_doc(host="http://127.0.0.1:8000")
    assert doc["status"] == "sampled" and doc["value"] == 4
    assert "compose" in doc["source"]
    PartitionDoc.model_validate(doc)


def test_unreadable_compose_config_falls_back_to_not_sampled(tmp_path: Path) -> None:
    doc = Sampler(SamplerSpec()).partitions_doc(
        host="http://127.0.0.1:8000", config_path=tmp_path / "missing.json"
    )
    assert doc["status"] == NOT_SAMPLED


def _runner(outputs: dict[str, str]) -> Any:
    calls: list[Sequence[str]] = []

    def run(argv: Sequence[str]) -> str:
        calls.append(argv)
        return outputs[argv[0]]

    run.calls = calls  # type: ignore[attr-defined]
    return run


def test_operator_commands_are_sampled_and_recorded_by_executable_only() -> None:
    run = _runner(
        {
            "replicas": '{"edge": 2, "workers": {"ingestion": 3, "projections": 1}}',
            "lag": '{"total": 120, "partitions": {"0": 60, "1": 60}}',
            "parts": '{"partitions": 8}',
        }
    )
    clock_values = iter(float(i) for i in range(100))
    sampler = Sampler(
        SamplerSpec(
            replicas_cmd=("replicas", "--token-looking-argument"),
            lag_cmd=("lag",),
            partitions_cmd=("parts",),
        ),
        run_command=run,
        clock=lambda: next(clock_values),
    )
    sampler.sample_once()
    sampler.sample_once()
    replicas = sampler.replicas_doc()
    assert replicas["status"] == "sampled" and len(replicas["samples"]) == 2
    assert replicas["samples"][0]["workers_per_pool"] == {"ingestion": 3, "projections": 1}
    assert replicas["samples"][1]["offset_seconds"] > replicas["samples"][0]["offset_seconds"]
    assert "token-looking" not in json.dumps(replicas)  # arguments never reach evidence
    assert sampler.lag_doc()["samples"][0]["lag_total"] == 120
    assert sampler.partitions_doc(host="https://example.invalid")["value"] == 8
    SeriesDoc.model_validate(replicas)


def test_a_failing_command_is_recorded_not_fatal() -> None:
    def broken(_argv: Sequence[str]) -> str:
        return "not json"

    sampler = Sampler(SamplerSpec(replicas_cmd=("x",), lag_cmd=("y",)), run_command=broken)
    sampler.sample_once()
    doc = sampler.replicas_doc()
    assert doc["status"] == "failed" and "error" in doc["samples"][0]
    SeriesDoc.model_validate(doc)
    assert sampler.lag_doc()["status"] == "failed"


def test_sampler_loop_stops_on_the_event() -> None:
    run = _runner({"r": '{"edge": 1}'})

    async def scenario() -> Sampler:
        sampler = Sampler(SamplerSpec(replicas_cmd=("r",), interval_seconds=0.01), run_command=run)
        stop = asyncio.Event()
        task = asyncio.create_task(sampler.run(stop))
        await asyncio.sleep(0.05)
        stop.set()
        await task
        return sampler

    sampler = asyncio.run(scenario())
    assert len(sampler.replicas) >= 1 and sampler.lag == []


def test_commands_run_as_argument_lists_without_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(argv: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen["argv"], seen["kwargs"] = argv, kwargs
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert default_run_command(("echo", "a b")) == "ok"
    assert seen["argv"] == ["echo", "a b"] and not seen["kwargs"].get("shell")


# -- assembled evidence -------------------------------------------------------------------------


def _sections(
    stages: list[dict[str, Any]], points: dict[str, Any], failure: str | None
) -> dict[str, Any]:
    plan = resolve_run("pilot", host="http://127.0.0.1:8000", duration_seconds=60, users=100)
    return assemble_sections(
        profile=PILOT_1K,
        plan=plan,
        stages=stages,
        observation_points=points,
        feed_connected=failure is None,
        feed_failure=failure,
        sampler=Sampler(SamplerSpec()),
        host="http://127.0.0.1:8000",
        capture=None,
        probe_rate=0.5,
    )


def _stage(label: str, accepted: int, p95: float) -> dict[str, Any]:
    return {
        "label": label,
        "users": 100,
        "duration_seconds_requested": 48,
        "locust_exit_code": 0,
        "status": "measured",
        "duration_seconds": 48.0,
        "achieved_events_per_second": accepted / 48.0,
        "events_accepted": accepted,
        "requests_total": 100,
        "requests_429": 4,
        "requests_error": 1,
        "events_rejected_by_edge": 0,
        "error_counts_by_type": {"http_429": 4, "http_503": 1},
        "latency_ms": {"p50": 10.0, "p95": p95, "p99": p95 * 2},
    }


def test_assembled_sections_validate_and_report_data_not_verdicts() -> None:
    samples = [ProbeSample(f"p{i}", f"e{i}", f"a{i}", 202, None, 1.0, None) for i in range(4)]
    base = build_evidence(
        samples, environment_label="t", rate_per_second=0.5, timeout_seconds=30.0, started_at=T0
    )
    sections = _sections(
        [_stage("warm", 10, 5.0), _stage("full", 4800, 30.0)],
        base["observation_points"],
        "ConnectionClosed",
    )
    doc = build_evidence(
        samples,
        environment_label="t",
        rate_per_second=0.5,
        timeout_seconds=30.0,
        started_at=T0,
        sections=sections,
    )
    parsed = validate_document(doc)
    assert doc["probe_feed"] == {"connected": False, "failure": "ConnectionClosed"}
    assert doc["throughput"]["measured_stage"] == "full"
    assert doc["throughput"]["events_accepted"] == 4800
    assert doc["throughput"]["requests_429"] == 4 and doc["throughput"]["requests_error"] == 1
    assert doc["edge_latency_ms"]["p95_ms"] == 30.0
    assert [s["label"] for s in doc["throughput"]["stages"]] == ["warm", "full"]
    assert doc["scaling"]["replicas"]["status"] == NOT_SAMPLED
    assert doc["scaling"]["consumer_lag"]["status"] == NOT_SAMPLED
    assert doc["scaling"]["partition_count"]["value"] == 4
    rows = {r["metric"]: r for r in doc["measured_vs_target"]}
    assert rows["achieved_events_per_second"]["meets_target"] is False  # 100/s against 1000/s
    assert rows["e2e_p95_seconds:catalog_visible"]["applicable_to_this_run"] is False
    assert rows["e2e_p95_seconds:catalog_visible"]["asserted"] is False
    assert parsed.profile is not None and parsed.profile["name"] == "pilot-1k"


def test_a_run_with_no_measured_stage_reports_not_measured() -> None:
    samples = [ProbeSample("p0", "e0", "a0", 202, None, 1.0, 1.0)]
    base = build_evidence(
        samples, environment_label="t", rate_per_second=0.5, timeout_seconds=30.0, started_at=T0
    )
    failed = {
        "label": "full",
        "users": 1,
        "duration_seconds_requested": 5,
        "status": "not_measured",
    }
    sections = _sections([failed], base["observation_points"], None)
    doc = build_evidence(
        samples,
        environment_label="t",
        rate_per_second=0.5,
        timeout_seconds=30.0,
        started_at=T0,
        sections=sections,
    )
    assert doc["throughput"]["status"] == "not_measured"
    assert doc["edge_latency_ms"]["status"] == "not_measured"
    rows = {r["metric"]: r for r in doc["measured_vs_target"]}
    assert rows["achieved_events_per_second"]["measured"] is None
    assert rows["achieved_events_per_second"]["meets_target"] is None
