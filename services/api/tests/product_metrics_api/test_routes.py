"""``/api/v1/metrics/product`` routes (PRP-134 item 5): blocks, statuses, denials, privacy."""

from __future__ import annotations

import json
import re

import pytest
from neurosphere_api.copilot.models import CopilotStatus
from neurosphere_api.metrics.product import ProductMetricsPlane, configure_product_metrics
from neurosphere_api.metrics.product import service as service_module

from product_metrics_api.metrics_api_support import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    AUDITOR,
    BASE,
    CUSTOMER_ADMIN,
    DOMAIN_ADMIN,
    EXPIRED,
    NOBODY,
    NOW,
    OUTSIDER,
    VIEWER,
    MetricsWorld,
    build,
)

FINANCE = "commercial:contoso:catalog:domain:finance"
OPERATIONS = "commercial:contoso:catalog:domain:operations"
DOMAIN_URL = f"{BASE}/domains/{FINANCE}"
CUSTOMER_URL = f"{BASE}/customer"


@pytest.fixture
def mw(monkeypatch: pytest.MonkeyPatch) -> MetricsWorld:
    monkeypatch.setattr(
        service_module, "read_copilot_status", lambda request: CopilotStatus(state="ready")
    )
    monkeypatch.delenv("NS_METRICS_MIN_GROUP", raising=False)
    return build()


def _blocks(response: object) -> dict[str, dict[str, object]]:
    return {b["key"]: b for b in response.json()["blocks"]}  # type: ignore[attr-defined]


def test_domain_route_carries_acceptance_and_completeness(mw: MetricsWorld) -> None:
    response = mw.get(VIEWER, DOMAIN_URL)
    assert response.status_code == 200, response.text
    blocks = _blocks(response)
    assert set(blocks) == {"recommendation_acceptance", "agent_metadata_completeness"}
    acceptance = blocks["recommendation_acceptance"]
    assert (acceptance["numerator"], acceptance["denominator"], acceptance["value"]) == (3, 4, 0.75)
    assert acceptance["source"] == "recommendations.match_metrics"
    assert acceptance["window_start"] and acceptance["window_end"]
    assert acceptance["data_origin"] == "synthetic"
    assert str(acceptance["target"]).startswith("Target (original PRD)")
    completeness = blocks["agent_metadata_completeness"]
    assert completeness["status"] == "measured" and completeness["source"] == "catalog.completeness"
    assert [p["label"] for p in completeness["parts"]] == [  # type: ignore[union-attr]
        "Owner",
        "Version label",
        "Capability tags",
    ]
    assert mw.matcher.calls[0][0] == FINANCE  # the matcher is asked about the path domain


def test_acceptance_is_null_not_zero_without_answers(mw: MetricsWorld) -> None:
    mw.matcher.accepts = mw.matcher.rejects = 0
    block = _blocks(mw.get(VIEWER, DOMAIN_URL))["recommendation_acceptance"]
    assert block["value"] is None and block["denominator"] == 0 and block["status"] == "measured"


def test_a_missing_upstream_degrades_only_its_block(mw: MetricsWorld) -> None:
    mw.app.state.agent_matcher = None
    mw.app.state.agent_matcher_unavailable = "search_unavailable"
    mw.app.state.catalog_repository = None
    blocks = _blocks(mw.get(VIEWER, DOMAIN_URL))
    assert blocks["recommendation_acceptance"]["reason"] == "search_unavailable"
    assert blocks["agent_metadata_completeness"]["reason"] == "catalog_unavailable"
    assert all(b["status"] == "unavailable" for b in blocks.values())
    assert mw.get(VIEWER, DOMAIN_URL).status_code == 200


def test_the_data_origin_label_follows_the_plane(mw: MetricsWorld) -> None:
    configure_product_metrics(
        mw.app, ProductMetricsPlane(usage=mw.usage, reason=None, data_origin="real")
    )
    assert _blocks(mw.get(VIEWER, DOMAIN_URL))["recommendation_acceptance"]["data_origin"] == "real"


def test_the_customer_route_reports_weekly_active_users_and_answer_time(mw: MetricsWorld) -> None:
    weeks = mw.fill_usage([5, 2, 4, 0])
    response = mw.get(CUSTOMER_ADMIN, CUSTOMER_URL)
    assert response.status_code == 200, response.text
    assert response.json()["min_group"] == 3
    blocks = _blocks(response)
    wau = blocks["copilot_weekly_active_users"]
    assert wau["status"] == "measured" and wau["numerator"] == 5
    holders = sum(
        1
        for (customer, _), doc in mw.world.h.repo._principals.items()  # pyright: ignore[reportPrivateUsage]
        if customer == "contoso" and doc.role_assignments
    )
    assert holders >= 8 and wau["denominator"] == holders  # counted at read time, roles only
    assert wau["value"] == 5 / holders and "as at read time" in str(wau["basis"])
    by_week = {w["week"]: w for w in wau["weeks"]}  # type: ignore[union-attr]
    assert list(by_week) == weeks and by_week[weeks[0]]["active_users"] == 5
    assert by_week[weeks[1]]["active_users"] is None and by_week[weeks[1]]["suppressed"] is True
    assert by_week[weeks[3]]["active_users"] is None
    time_block = blocks["copilot_answer_time"]
    assert time_block["status"] == "measured"
    latest = time_block["weeks"][0]  # type: ignore[index]
    assert latest["sample_count"] == 6 and latest["median_ms"] is not None
    assert set(latest["outcomes"]) <= {"done", "abstain", "other"}
    comparison = time_block["comparison"]
    assert (comparison["status"], comparison["reason"]) == ("not_measurable", "no_baseline")  # type: ignore[index]


def test_a_small_week_withholds_the_count_and_the_ratio(mw: MetricsWorld) -> None:
    mw.fill_usage([2, 2], turns_per_week=2)
    blocks = _blocks(mw.get(CUSTOMER_ADMIN, CUSTOMER_URL))
    wau = blocks["copilot_weekly_active_users"]
    assert wau["status"] == "insufficient_data" and wau["reason"] == "group_below_minimum"
    assert wau["numerator"] is None and wau["value"] is None
    assert blocks["copilot_answer_time"]["status"] == "insufficient_data"
    latest = blocks["copilot_answer_time"]["weeks"][0]  # type: ignore[index]
    assert latest["median_ms"] is None and latest["sample_count"] is None


def test_the_group_size_is_configurable(mw: MetricsWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    mw.fill_usage([5])
    monkeypatch.setenv("NS_METRICS_MIN_GROUP", "6")
    wau = _blocks(mw.get(CUSTOMER_ADMIN, CUSTOMER_URL))["copilot_weekly_active_users"]
    assert wau["status"] == "insufficient_data"


def test_usage_off_and_store_failure_and_copilot_off_are_reasons_not_errors(
    mw: MetricsWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    mw.fill_usage([5])
    mw.usage.fail = RuntimeError("down")
    blocks = _blocks(mw.get(CUSTOMER_ADMIN, CUSTOMER_URL))
    assert {b["reason"] for b in blocks.values()} == {"usage_store_unavailable"}
    configure_product_metrics(
        mw.app,
        ProductMetricsPlane(
            usage=None, reason="usage_disabled", data_origin="real", clock=lambda: NOW
        ),
    )
    blocks = _blocks(mw.get(CUSTOMER_ADMIN, CUSTOMER_URL))
    assert {b["reason"] for b in blocks.values()} == {"usage_disabled"}
    comparison: dict[str, object] = blocks["copilot_answer_time"]["comparison"]  # type: ignore[assignment]
    assert comparison["reason"] == "no_baseline"
    monkeypatch.setattr(
        service_module, "read_copilot_status", lambda request: CopilotStatus(state="disabled")
    )
    blocks = _blocks(mw.get(CUSTOMER_ADMIN, CUSTOMER_URL))
    assert {b["reason"] for b in blocks.values()} == {"copilot_disabled"}


def test_the_current_partial_week_is_never_reported(mw: MetricsWorld) -> None:
    weeks = mw.fill_usage([5])
    assert weeks == ["2026-W51"]
    blocks = _blocks(mw.get(CUSTOMER_ADMIN, CUSTOMER_URL))
    assert "2026-W52" not in json.dumps(blocks)


@pytest.mark.parametrize("who", [OUTSIDER, AUDITOR, NOBODY, EXPIRED, None])
def test_domain_route_denials(mw: MetricsWorld, who: str | None) -> None:
    mw.world.h.clock.now += 30 if who == EXPIRED else 0
    response = mw.get(who, DOMAIN_URL)
    assert response.status_code == (401 if who is None else 403), response.text
    assert "blocks" not in response.text


@pytest.mark.parametrize("who", [VIEWER, ANALYST, AUDITOR, DOMAIN_ADMIN, OUTSIDER, NOBODY, None])
def test_customer_route_denials(mw: MetricsWorld, who: str | None) -> None:
    mw.fill_usage([9])
    response = mw.get(who, CUSTOMER_URL)
    assert response.status_code == (401 if who is None else 403), response.text
    assert "weeks" not in response.text and "numerator" not in response.text


def test_unknown_and_unreadable_domains_answer_the_same(mw: MetricsWorld) -> None:
    other = mw.get(VIEWER, f"{BASE}/domains/{OPERATIONS}")
    ghost = mw.get(VIEWER, f"{BASE}/domains/commercial:contoso:catalog:domain:ghost")
    assert other.status_code == ghost.status_code == 403
    drop = ("detail", "instance", "correlation_id")
    assert {k: v for k, v in other.json().items() if k not in drop} == {
        k: v for k, v in ghost.json().items() if k not in drop
    }


def test_responses_carry_no_person_digest_or_conversation_identifier(mw: MetricsWorld) -> None:
    mw.fill_usage([5, 5, 5, 5])
    text = mw.get(CUSTOMER_ADMIN, CUSTOMER_URL).text + mw.get(VIEWER, DOMAIN_URL).text
    assert re.search(r"[0-9a-f]{64}", text) is None  # no digest
    assert "principal-" not in text and "00000000-0000-4000" not in text
    assert "conversation" not in text.lower()


def test_no_route_lists_or_ranks_people(mw: MetricsWorld) -> None:
    paths = sorted(p for p in mw.app.openapi()["paths"] if p.startswith(BASE))
    assert paths == [f"{BASE}/customer", f"{BASE}/domains/{{domain}}"]


def test_no_block_carries_a_verdict(mw: MetricsWorld) -> None:
    mw.fill_usage([5])
    text = (mw.get(CUSTOMER_ADMIN, CUSTOMER_URL).text + mw.get(VIEWER, DOMAIN_URL).text).lower()
    for banned in ("healthy", "on track", "passed", "failed", '"pass"', "achieved", "goal met"):
        assert banned not in text


def test_allowed_reads_are_audited_without_numbers(mw: MetricsWorld) -> None:
    assert mw.get(VIEWER, DOMAIN_URL).status_code == 200
    assert "metrics.product_read" in mw.operations()
    assert mw.get(CUSTOMER_ADMIN, CUSTOMER_URL).status_code == 200
    assert "metrics.product_read" in mw.operations("contoso.read-audit")


def test_a_customer_query_parameter_changes_nothing(mw: MetricsWorld) -> None:
    mw.fill_usage([5])
    plain = mw.get(CUSTOMER_ADMIN, CUSTOMER_URL).json()
    spoof = mw.get(CUSTOMER_ADMIN, CUSTOMER_URL, customer_id="fabrikam").json()
    assert plain["blocks"] == spoof["blocks"]
    assert NOW.year == 2026
