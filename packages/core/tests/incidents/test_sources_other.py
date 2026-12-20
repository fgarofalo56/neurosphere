"""Budget, anomaly-recommendation and control-evidence sources (PRP-132 AC3 at unit level)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from neurosphere_core.finops.budget_eval.status import BudgetStatus
from neurosphere_core.incidents.models import format_ts
from neurosphere_core.incidents.sources import (
    BudgetSource,
    ControlSource,
    InMemoryRecommendationRows,
    RecommendationSource,
)

from .incident_world import AGENT_A, DOMAIN_A, DOMAIN_B, NOW, make_rule

# Credential-shaped text inside a source record must never reach a signal.
TOKEN_SHAPED = "sk-" + "a1B2" * 12


def _status(budget_id: str, crossed: tuple[int, ...], domain: str = DOMAIN_A) -> BudgetStatus:
    return BudgetStatus(
        budget_id=budget_id,
        domain_id=domain,
        period="monthly",
        period_start=datetime(2026, 12, 1, tzinfo=NOW.tzinfo),
        period_end=datetime(2027, 1, 1, tzinfo=NOW.tzinfo),
        currency="USD",
        limit="1000.00",
        state="ok",
        spent="950.00",
        percent="95",
        crossed=crossed,
        thresholds=(50, 80, 100),
    )


async def test_budget_crossings_signal_with_ids_and_no_amounts() -> None:
    async def statuses(customer: str, domain: str, now: datetime) -> list[BudgetStatus]:
        assert (customer, domain) == ("acme", DOMAIN_A)
        return [_status("ops", (50, 80)), _status("idle", ()), _status("foreign", (100,), DOMAIN_B)]

    rule = make_rule(
        source="budget_threshold",
        conditions={"min_severity": "low", "count_threshold": 1, "window_minutes": 60},
    )
    read = await BudgetSource(statuses).read(rule, NOW, {})
    assert [s.subject_id for s in read.signals] == ["commercial:acme:finops:budget:ops"]
    signal = read.signals[0]
    assert signal.severity == "high"
    assert signal.evidence == (("budget", "ops"),)
    assert "950" not in repr(signal) and "1000" not in repr(signal)
    assert read.dropped == 1  # the foreign-domain status


def _recommendation(rec_id: str, kind: str, created: datetime, **extra: Any) -> dict[str, Any]:
    return {
        "recommendation_id": rec_id,
        "cloud": "commercial",
        "customer_id": "acme",
        "domain_id": DOMAIN_A,
        "kind": kind,
        "subject_ids": [AGENT_A],
        "created_at": format_ts(created),
        "rationale": TOKEN_SHAPED,
        **extra,
    }


async def test_anomaly_recommendations_signal_and_never_copy_other_fields() -> None:
    rows = InMemoryRecommendationRows(
        [
            _recommendation("commercial:acme:recs:recommendation:r1", "cost_spike", NOW),
            _recommendation("commercial:acme:recs:recommendation:r2", "unused_agent", NOW),
            _recommendation(
                "commercial:acme:recs:recommendation:r3",
                "latency_degradation",
                NOW - timedelta(days=2),
            ),
            _recommendation(
                "commercial:acme:recs:recommendation:r4",
                "error_rate_degradation",
                NOW,
                domain_id=DOMAIN_B,
            ),
        ]
    )
    rule = make_rule(
        source="recommendation",
        conditions={"min_severity": "low", "count_threshold": 1, "window_minutes": 60},
    )
    read = await RecommendationSource(rows).read(rule, NOW + timedelta(minutes=1), {})
    assert [s.evidence for s in read.signals] == [
        (("recommendation", "commercial:acme:recs:recommendation:r1"),)
    ]
    assert TOKEN_SHAPED not in repr(read)
    narrowed = make_rule(
        source="recommendation",
        conditions={
            "min_severity": "low",
            "count_threshold": 1,
            "window_minutes": 60,
            "recommendation_kinds": ["latency_degradation"],
        },
    )
    assert (await RecommendationSource(rows).read(narrowed, NOW, {})).signals == []


async def test_a_record_naming_another_customer_is_dropped() -> None:
    rows = InMemoryRecommendationRows(
        [
            _recommendation(
                "commercial:acme:recs:recommendation:r9",
                "cost_spike",
                NOW,
                subject_ids=["commercial:globex:foundry:agent:x"],
            )
        ]
    )
    rule = make_rule(
        source="recommendation",
        conditions={"min_severity": "low", "count_threshold": 1, "window_minutes": 60},
    )
    read = await RecommendationSource(rows).read(rule, NOW, {})
    assert read.signals == [] and read.dropped == 1


class Words:
    def __init__(self) -> None:
        self.words: dict[str, str] = {}

    async def __call__(self, customer: str, domain: str, now: datetime) -> Mapping[str, str]:
        return dict(self.words)


async def test_a_control_signals_when_its_evidence_word_worsens() -> None:
    words = Words()
    words.words = {
        "ac-2": "evidence_present",
        "au-6": "evidence_present",
        "cu-1": "customer_responsibility",
    }
    rule = make_rule(
        source="control_failure",
        conditions={"min_severity": "low", "count_threshold": 1, "window_minutes": 60},
    )
    source = ControlSource(words)
    first = await source.read(rule, NOW, {})
    assert first.signals == []  # baseline only
    assert first.state is not None
    words.words["ac-2"] = "no_evidence"
    later = NOW + timedelta(minutes=10)
    second = await source.read(rule, later, first.state)
    assert [s.subject_id for s in second.signals] == ["commercial:acme:compliance:control:ac-2"]
    assert second.signals[0].severity == "high"
    assert second.signals[0].evidence == (("control", "ac-2"),)
    assert second.state is not None
    # Still degraded: same episode, same dedup key (no repeat, not cleared).
    third = await source.read(rule, later + timedelta(minutes=10), second.state)
    assert [s.dedup_key for s in third.signals] == [s.dedup_key for s in second.signals]
    # Back to present: the episode ends and nothing is reported.
    words.words["ac-2"] = "evidence_present"
    fourth = await source.read(rule, later + timedelta(minutes=20), third.state or second.state)
    assert fourth.signals == []
