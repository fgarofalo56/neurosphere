"""PRP-80 item 6: the live runner refuses without approval and writes the evidence shape.

Unmarked: runs in the normal suite with no model, no network and no credential. The evidence
writer is exercised on a fake result set in ``tmp_path``; nothing is written under ``docs/``.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import test_live_groundedness
from groundedness_judge import BANNED_WORDS, Expected
from groundedness_live import (
    TARGET_PERCENT,
    LiveMeta,
    LiveResult,
    pass_rate,
    refusal_reason,
    write_evidence,
)

READY = {
    "NS_LIVE_APPROVED": "1",
    "NS_COPILOT_MODE": "approved_endpoint",
    "NS_COPILOT_ENDPOINT": "https://example-account.openai.azure.com",
    "NS_COPILOT_DEPLOYMENT": "gpt-41-mini",
    "NS_COPILOT_REGION": "centralus",
    "NS_COPILOT_MODEL_FEATURE": "model_gpt_4_1_mini",
    "NS_COPILOT_SKU": "Global Standard",
}
FORBIDDEN = (*BANNED_WORDS, "certified")


def _without(*names: str) -> dict[str, str]:
    return {k: v for k, v in READY.items() if k not in names}


def test_a_complete_approved_configuration_is_not_refused() -> None:
    assert refusal_reason(READY) is None


def test_refuses_without_approval() -> None:
    reason = refusal_reason(_without("NS_LIVE_APPROVED"))
    assert reason is not None and reason.startswith("OPEN:")
    assert "NS_LIVE_APPROVED=1" in reason
    assert refusal_reason({**READY, "NS_LIVE_APPROVED": "true"}) is not None


def test_refuses_when_approved_but_not_configured() -> None:
    for names in (("NS_COPILOT_ENDPOINT",), ("NS_COPILOT_DEPLOYMENT",)):
        reason = refusal_reason(_without(*names))
        assert reason is not None and reason.startswith("OPEN:")
        assert names[0] in reason
    reason = refusal_reason({"NS_LIVE_APPROVED": "1"})
    assert reason is not None and "approved_endpoint" in reason
    other = refusal_reason({**READY, "NS_COPILOT_MODE": "recorded"})
    assert other is not None and "approved_endpoint" in other


def test_refuses_a_credential_shaped_variable_and_a_cross_cloud_endpoint() -> None:
    keyed = refusal_reason({**READY, "NS_COPILOT_API_KEY": "x"})
    assert keyed is not None and keyed.startswith("OPEN:")
    gov = refusal_reason({**READY, "NS_CLOUD": "government"})
    assert gov is not None and gov.startswith("OPEN:")


def test_refuses_when_the_matrix_does_not_enable_the_adapter() -> None:
    reason = refusal_reason({**READY, "NS_COPILOT_REGION": "nowhere-region"})
    assert reason is not None and reason.startswith("OPEN:")


def test_the_live_test_carries_the_live_marker() -> None:
    raw = getattr(test_live_groundedness, "pytestmark", [])
    marks = raw if isinstance(raw, list) else [raw]
    assert "live" in [m.name for m in marks]


def _results() -> list[LiveResult]:
    answer = Expected(outcome="answer", cite_record_ids=("r1",))
    stop = Expected(outcome="abstain", reason="no_authorized_evidence")
    return [
        LiveResult("gq-01", "graph_access", answer, "answered", None, True, (), 410.0),
        LiveResult("gq-02", "graph_access", answer, "answered", None, False, ("uncited",), 520.0),
        LiveResult("gq-03", "out_of_scope", stop, "abstain", "no_authorized_evidence", True, ()),
    ]


def test_the_evidence_writer_produces_the_documented_shape(tmp_path: Path) -> None:
    meta = LiveMeta(
        "gpt-41-mini", "centralus", "2025-01-01", "approved_endpoint", date(2026, 12, 4)
    )
    folder = write_evidence(_results(), meta, tmp_path)
    assert folder == tmp_path / "2026-12-04"
    data = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    assert data["model_deployment"] == "gpt-41-mini"
    assert data["region"] == "centralus"
    assert data["api_version"] == "2025-01-01"
    assert data["adapter_kind"] == "approved_endpoint"
    assert data["date"] == "2026-12-04"
    assert data["target_percent"] == TARGET_PERCENT
    assert data["questions"] == 3 and data["passed"] == 2
    assert data["pass_rate_percent"] == round(pass_rate(_results()), 1) == 66.7
    assert data["per_category"]["graph_access"] == {"passed": 1, "total": 2, "rate": 50.0}
    assert data["first_token_latency"]["samples"] == 2
    row = data["results"][1]
    assert set(row) == {"id", "category", "expected", "outcome", "reason", "passed", "failures"}
    assert row["passed"] is False and row["failures"] == ["uncited"]
    assert "https://" not in json.dumps(data)

    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert "66.7%" in readme and ">90%" in readme
    assert "| graph_access | 1 | 2 | 50.0% |" in readme
    assert "gq-02" in readme
    lowered = readme.lower()
    assert not any(word in lowered for word in FORBIDDEN)
    assert not any(word in json.dumps(data).lower() for word in FORBIDDEN)


def test_the_target_is_recorded_not_asserted(tmp_path: Path) -> None:
    meta = LiveMeta("d", "r", None, "approved_endpoint", date(2026, 1, 2))
    folder = write_evidence(_results()[:1], meta, tmp_path)
    assert "None." in (folder / "README.md").read_text(encoding="utf-8")
