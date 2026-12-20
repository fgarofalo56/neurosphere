"""Alert-rule validation (PRP-132 item 1).

A rule is the PRP-110 ``AlertRule`` contract plus these checks, each a 422 with a reason code:

* the source must be one of the four this release evaluates (``alert_rule_source_unknown`` for a
  value outside the contract, ``alert_rule_source_not_supported`` for ``capture_failure``);
* ``on_match`` must open an incident (``notify`` alone has no event class to publish under; the
  contract's ``incident_*`` classes need an incident): ``alert_rule_on_match_not_supported``;
* every threshold inside its contract range (``alert_rule_invalid`` naming the field);
* a cooldown of at least one minute (``alert_rule_cooldown_too_short``; the contract unit is
  minutes, so "under 60 seconds" is 0 or less);
* the rule's ``domain_id`` and ``cloud`` belong to the caller's cloud and customer
  (``alert_rule_scope_outside_customer``);
* list filters that do not apply to the source are refused by the contract.

:func:`parse_rule_input` builds the record from request fields; the caller sets ids, version,
cloud and customer from the derived scope, never from the body.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from pydantic import ValidationError

from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from neurosphere_core.incidents.models import (
    COOLDOWN_TOO_SHORT,
    DEFAULT_COOLDOWN_MINUTES,
    ON_MATCH_NOT_SUPPORTED,
    RULE_INVALID,
    SCHEMA_VERSION,
    SCOPE_OUTSIDE_CUSTOMER,
    SOURCE_NOT_SUPPORTED,
    SOURCE_UNKNOWN,
    SUPPORTED_SOURCES,
    AlertRule,
    invalid,
)

__all__ = ["CONTRACT_SOURCES", "RULE_FIELDS", "build_rule", "check_rule_scope"]

CONTRACT_SOURCES: Final = frozenset(
    {"policy_violation", "budget_threshold", "recommendation", "control_failure", "capture_failure"}
)
#: Body fields a person may set; everything else comes from the scope or the store.
RULE_FIELDS: Final = frozenset(
    {
        "display_name",
        "domain_id",
        "source",
        "conditions",
        "on_match",
        "enabled",
        "severity",
        "cooldown_minutes",
    }
)
_ON_MATCH: Final = frozenset({"open_incident", "notify_and_open_incident"})


def _contract_error(exc: ValidationError) -> InvalidSchemaError:
    issues = [
        ValidationIssue("/" + "/".join(str(p) for p in err["loc"]), err["type"])
        for err in exc.errors()[:20]
    ]
    error = InvalidSchemaError("the alert rule does not match its contract", reason=RULE_INVALID)
    error.errors = tuple(issues)
    return error


def check_rule_scope(domain_id: str, cloud: str, customer_id: str) -> None:
    """The rule's domain must be in the caller's cloud and customer."""
    if not isinstance(domain_id, str) or not domain_id.startswith(f"{cloud}:{customer_id}:"):
        raise invalid(SCOPE_OUTSIDE_CUSTOMER, "/domain_id", "the domain is outside this customer")


def build_rule(
    body: Mapping[str, Any],
    *,
    alert_rule_id: str,
    version: int,
    cloud: str,
    customer_id: str,
) -> AlertRule:
    """Validated rule from request fields (unknown fields are refused by the contract)."""
    source = body.get("source")
    if source not in CONTRACT_SOURCES:
        raise invalid(SOURCE_UNKNOWN, "/source", "unknown signal source")
    if source not in SUPPORTED_SOURCES:
        raise invalid(SOURCE_NOT_SUPPORTED, "/source", "this signal source is not evaluated")
    if body.get("on_match") not in _ON_MATCH:
        raise invalid(ON_MATCH_NOT_SUPPORTED, "/on_match", "a rule must open an incident")
    cooldown = body.get("cooldown_minutes", DEFAULT_COOLDOWN_MINUTES)
    if isinstance(cooldown, int) and not isinstance(cooldown, bool) and cooldown < 1:
        raise invalid(COOLDOWN_TOO_SHORT, "/cooldown_minutes", "the cooldown is under 60 seconds")
    domain_id = body.get("domain_id")
    check_rule_scope(domain_id if isinstance(domain_id, str) else "", cloud, customer_id)
    unknown = sorted(set(body) - RULE_FIELDS)
    if unknown:
        raise invalid(RULE_INVALID, "/" + unknown[0], "unknown field")
    document = {
        **{k: v for k, v in body.items() if k in RULE_FIELDS},
        "cooldown_minutes": cooldown,
        "schema_version": SCHEMA_VERSION,
        "alert_rule_id": alert_rule_id,
        "version": version,
        "cloud": cloud,
        "customer_id": customer_id,
    }
    try:
        rule = AlertRule.model_validate(document)
    except ValidationError as exc:
        raise _contract_error(exc) from None
    # The contract's allOf (a list filter only for its own source) is not in the binding.
    conditions = rule.conditions
    for name, owner in _FILTER_SOURCE.items():
        if getattr(conditions, name) and source != owner:
            raise invalid(RULE_INVALID, f"/conditions/{name}", "filter does not apply here")
    return rule


_FILTER_SOURCE: Final = {
    "policy_ids": "policy_violation",
    "recommendation_kinds": "recommendation",
    "control_ids": "control_failure",
}
