# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    StrictBool,
    StrictInt,
    StrictStr,
)

from ...admin.v1 import common
from ...catalog.v1 import common as common_1
from ...policy.v1 import policy_definition


class RecommendationKind(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[a-z][a-z0-9_]{0,63}$")]


class ControlId(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[a-z0-9][a-z0-9._-]{0,95}$")]


class AlertRuleConditions(BaseModel):
    """
    What must hold within the window for the rule to match. The list filters narrow the source and default to empty, which means every policy, kind or control.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    min_severity: policy_definition.PolicySeverity
    """
    Lowest signal severity that counts toward the threshold.
    """
    policy_ids: Annotated[
        list[common.Slug] | None, Field(max_length=32, validate_default=True)
    ] = []
    """
    Policy ids the rule is limited to, at most 32; empty means every policy.
    """
    recommendation_kinds: Annotated[
        list[RecommendationKind] | None, Field(max_length=16, validate_default=True)
    ] = []
    """
    Recommendation kinds the rule is limited to, at most 16; empty means every kind.
    """
    control_ids: Annotated[list[ControlId] | None, Field(max_length=32, validate_default=True)] = []
    """
    Control ids the rule is limited to, at most 32; empty means every control.
    """
    count_threshold: Annotated[StrictInt, Field(ge=1, le=1000)]
    """
    Number of matching signals within the window that triggers the rule, 1 to 1000.
    """
    window_minutes: Annotated[StrictInt, Field(ge=1, le=10080)]
    """
    Length of the evaluation window in minutes, 1 to 10080 (one week).
    """


class AlertRule(BaseModel):
    """
    An operator-defined rule that turns a governance signal into a notification, an incident or both (PRP-110; container alert_rules, declared by PRP-127; evaluated by PRP-132). A rule names a signal source, the conditions that must hold within a time window, and what to do on a match. It carries no recipients (subscriptions decide who is told) and no captured content. severity is the severity the rule sets on the incident it opens; cooldown_minutes is how long after an incident resolves before the same subject may open a new one.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_1.SchemaVersion
    alert_rule_id: common.Slug
    """
    Lowercase operator-chosen identifier, unique per customer.
    """
    version: Annotated[StrictInt, Field(ge=1)]
    """
    Version of this record, incremented on every accepted write.
    """
    cloud: common_1.Cloud
    customer_id: common_1.CustomerId
    domain_id: common_1.DomainId
    display_name: common.DisplayName
    source: Literal[
        "policy_violation",
        "budget_threshold",
        "recommendation",
        "control_failure",
        "capture_failure",
    ]
    """
    Signal source the rule watches. Open-ended: readers must tolerate unknown values.
    """
    conditions: AlertRuleConditions
    on_match: Literal["notify", "open_incident", "notify_and_open_incident"]
    enabled: StrictBool
    severity: policy_definition.PolicySeverity
    """
    Severity the rule sets on the incident it opens; a signal source may raise it.
    """
    cooldown_minutes: Annotated[StrictInt | None, Field(ge=1, le=1440)] = 15
    """
    Minutes after an incident resolves before the same subject may open a new one, 1 to 1440 (default 15).
    """
