"""The capture-on load carries capturable, synthetic content (offline: no locust, no network)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from neurosphere_core.interactions import extract_body_parts
from profiles.definitions import PILOT
from profiles.scenarios import RequestPlanner, SyntheticProducer

from .capture_content import (
    CAPTURE_SCENARIOS,
    PROMPT_FIELD,
    RESPONSE_FIELD,
    SYNTHETIC_CONTENT,
    CaptureRequestPlanner,
    add_content,
    iter_content_strings,
)
from .capture_runner import CAPTURE_LOCUSTFILE, build_capture_command
from .profiles import CAPTURE_CONTENT_CAVEAT, CAPTURE_ON, LOAD_DOMAIN, capture_section

RUN_ID = "testrun"


def _planner() -> CaptureRequestPlanner:
    producers = [
        SyntheticProducer("prod-test-0", "load-test", "commercial", ("src-test-0-0",), "x" * 8),
        SyntheticProducer("prod-test-1", "load-test", "commercial", ("src-test-1-0",), "y" * 8),
    ]
    return CaptureRequestPlanner(
        RequestPlanner(PILOT, producers, run_id=RUN_ID, skew_multiple=10.0, seed=3)
    )


def test_every_event_carries_prompt_and_response_in_the_shape_the_edge_reads() -> None:
    planner = _planner()
    request = planner.build("hot_key")
    events = json.loads(request.body)
    assert events
    for event in events:
        # the edge collects from the raw CloudEvent; the body fields sit inside ``data``
        assert PROMPT_FIELD in event["data"]
        assert RESPONSE_FIELD in event["data"]
        body = extract_body_parts(event)
        assert body is not None
        assert {part.part for part in body.parts} == {"prompt", "response"}


def test_hot_key_content_goes_to_the_load_domain_only() -> None:
    request = _planner().build("hot_key")
    assert set(request.domains) == {LOAD_DOMAIN}
    assert {e["data"]["domain_id"] for e in json.loads(request.body)} == {LOAD_DOMAIN}


@pytest.mark.parametrize("scenario", sorted(set(CAPTURE_SCENARIOS)))
def test_all_content_is_synthetic_and_unique(scenario: str) -> None:
    planner = _planner()
    strings = iter_content_strings(planner.build(scenario).body)
    strings += iter_content_strings(planner.build(scenario).body)
    assert strings
    assert all(SYNTHETIC_CONTENT.fullmatch(text) for text in strings)
    assert len(strings) == len(set(strings))


def test_only_content_bearing_scenarios_are_accepted() -> None:
    with pytest.raises(ValueError, match="content-bearing"):
        _planner().build("otlp_traces")


def test_scenario_rotation_is_mostly_hot_key() -> None:
    planner = _planner()
    picked = [planner.next_scenario() for _ in range(len(CAPTURE_SCENARIOS) * 2)]
    assert set(picked) == set(CAPTURE_SCENARIOS)
    assert picked.count("hot_key") > picked.count("baseline_skew")


def test_add_content_leaves_non_event_items_alone() -> None:
    body, nxt = add_content(
        json.dumps([{"no": "data"}, "text", {"data": {"a": 1}}]).encode(), start=7
    )
    out = json.loads(body)
    assert out[0] == {"no": "data"}
    assert out[1] == "text"
    assert out[2]["data"][PROMPT_FIELD] == "synthetic load prompt 000007"
    assert nxt == 8


def test_content_is_not_added_to_the_base_scenarios() -> None:
    base = RequestPlanner(
        PILOT,
        [SyntheticProducer("prod-test-0", "load-test", "commercial", ("src-test-0-0",), "x" * 8)],
        run_id=RUN_ID,
        skew_multiple=10.0,
    ).build("hot_key")
    assert iter_content_strings(base.body) == []


def test_capture_command_runs_the_capture_locustfile_isolated() -> None:
    from profiles.definitions import resolve_run

    plan = resolve_run("pilot", host="http://127.0.0.1:8000", duration_seconds=10, users=1)
    command = build_capture_command(plan)
    assert command[command.index("-f") + 1] == str(CAPTURE_LOCUSTFILE)
    assert CAPTURE_LOCUSTFILE.is_file()
    assert "--isolated" in command


def test_locust_is_not_imported_in_this_session() -> None:
    assert "locust" not in sys.modules
    assert "gevent" not in sys.modules
    source = Path(__file__).with_name("capture_content.py").read_text(encoding="utf-8")
    assert "import locust" not in source
    spec = importlib.util.find_spec("ingest_e2e.capture_content")
    assert spec is not None


def test_evidence_states_what_was_sent() -> None:
    section = capture_section(
        CAPTURE_ON,
        before={"captured": 0, "capture_shed": 0, "ingest_overloaded": 0},
        after={"captured": 5, "capture_shed": 2, "ingest_overloaded": 0},
        policy_setup="operator command succeeded: seed",
        events_accepted=100,
        requests_429=0,
    )
    assert section is not None
    assert "locustfile_capture.py" in section["load_scenario"]
    assert "'prompt'" in section["content_shape"]
    assert "'response'" in section["content_shape"]
    assert "operator's setup supplies" not in section["content_caveat"]
    assert "locustfile_capture.py" in CAPTURE_CONTENT_CAVEAT
    assert section["synthetic_content_only"] is True
