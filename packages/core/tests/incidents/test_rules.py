"""Alert-rule validation (PRP-132 AC6 at unit level)."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.incidents import build_rule

from .incident_world import CLOUD, CUSTOMER, DOMAIN_A, rule_body


def _build(**overrides: Any) -> Any:
    return build_rule(
        rule_body(**overrides), alert_rule_id="r1", version=1, cloud=CLOUD, customer_id=CUSTOMER
    )


def test_a_valid_rule_takes_ids_from_the_caller_not_the_body() -> None:
    rule = _build()
    assert rule.alert_rule_id.root == "r1"
    assert rule.customer_id.root == CUSTOMER
    assert rule.domain_id.root == DOMAIN_A
    assert rule.cooldown_minutes == 15


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"source": "telemetry_query"}, "alert_rule_source_unknown"),
        ({"source": "capture_failure"}, "alert_rule_source_not_supported"),
        ({"on_match": "notify"}, "alert_rule_on_match_not_supported"),
        ({"cooldown_minutes": 0}, "alert_rule_cooldown_too_short"),
        ({"domain_id": "commercial:globex:catalog:domain:a"}, "alert_rule_scope_outside_customer"),
        ({"domain_id": "government:acme:catalog:domain:a"}, "alert_rule_scope_outside_customer"),
        (
            {"conditions": {"min_severity": "low", "count_threshold": 0, "window_minutes": 5}},
            "alert_rule_invalid",
        ),
        (
            {"conditions": {"min_severity": "low", "count_threshold": 1, "window_minutes": 99999}},
            "alert_rule_invalid",
        ),
        ({"cooldown_minutes": 5000}, "alert_rule_invalid"),
        ({"severity": "urgent"}, "alert_rule_invalid"),
        ({"customer_id": "globex"}, "alert_rule_invalid"),
        (
            {
                "source": "budget_threshold",
                "conditions": {
                    "min_severity": "low",
                    "count_threshold": 1,
                    "window_minutes": 5,
                    "policy_ids": ["p1"],
                },
            },
            "alert_rule_invalid",
        ),
    ],
)
def test_invalid_rules_are_422_with_a_reason(overrides: dict[str, Any], reason: str) -> None:
    with pytest.raises(InvalidSchemaError) as caught:
        _build(**overrides)
    assert caught.value.reason == reason
