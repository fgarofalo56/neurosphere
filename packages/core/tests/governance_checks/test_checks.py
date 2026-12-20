"""PRP-129 criterion 2: each check, every status and every reason code."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from neurosphere_core.governance.checks import (
    REASON_CODES,
    CheckSettings,
    RegistrationChecker,
    RiskSystem,
)
from neurosphere_core.governance.checks.memory import (
    InMemoryApprovalReader,
    InMemoryCatalogReader,
    InMemoryRiskReader,
    InMemorySafetyReader,
    InMemoryViolationReader,
    UnavailableReader,
)

from .checks_world import (
    AGENT_A,
    CI,
    DOMAIN_A,
    HASH_A,
    HASH_B,
    NOW,
    VERSION_A,
    VERSION_A1,
    agent,
    request,
    statuses,
    version,
)


class _Boom:
    """A reader that fails with an unexpected error (not a plane outage)."""

    def __getattr__(self, name: str) -> Any:
        async def boom(*args: object, **kwargs: object) -> object:
            raise RuntimeError("unexpected")

        return boom


@dataclass
class Scenario:
    check: str
    status: str
    reason: str
    entities: tuple[Any, ...] = ()
    req: dict[str, Any] | None = None
    approvals: Any = None
    violations: Any = None
    risk: Any = None
    safety: Any = None
    settings: CheckSettings | None = None
    truncate_versions: bool = False
    catalog: Any = None
    patch: Callable[[RegistrationChecker], None] | None = None


def _risk(tier: str | None = "limited", *, approved: bool = False, state: str = "registered"):
    reader = InMemoryRiskReader()
    reader.add(RiskSystem("claims", DOMAIN_A, state), [AGENT_A], tier=tier, approved=approved)
    return reader


def _violations(*severities: str, truncated: bool = False) -> InMemoryViolationReader:
    return InMemoryViolationReader({VERSION_A: list(severities)}, truncated)


def _raise_registered(checker: RegistrationChecker) -> None:
    def broken(*args: object, **kwargs: object) -> object:
        raise RuntimeError("unexpected")

    checker._registered = broken  # type: ignore[method-assign]


BASE = (agent(), version())
AGENT_ONLY = {"agent_id": AGENT_A, "agent_version_id": None}

SCENARIOS: dict[str, Scenario] = {
    # registered
    "registered": Scenario("registered", "pass", "registered", BASE),
    "missing": Scenario("registered", "fail", "not_registered", (agent(),)),
    "deprecated": Scenario(
        "registered", "fail", "version_deprecated", (version(lifecycle_status="deprecated"),)
    ),
    "retired": Scenario(
        "registered", "fail", "version_retired", (version(lifecycle_status="retired"),)
    ),
    "agent_ok": Scenario("registered", "pass", "registered", BASE, AGENT_ONLY),
    "agent_deprecated": Scenario(
        "registered",
        "fail",
        "agent_deprecated",
        (agent(lifecycle_status="deprecated"),),
        AGENT_ONLY,
    ),
    "agent_retired": Scenario(
        "registered", "fail", "agent_retired", (agent(lifecycle_status="retired"),), AGENT_ONLY
    ),
    "hash_mismatch": Scenario(
        "registered", "fail", "config_hash_mismatch", BASE, {"config_hash": HASH_B}
    ),
    "hash_absent": Scenario(
        "registered",
        "fail",
        "config_hash_mismatch",
        (version(config_hash=None),),
        {"config_hash": HASH_A},
    ),
    "semver_mismatch": Scenario("registered", "fail", "semver_mismatch", BASE, {"semver": "9.9.9"}),
    "by_semver": Scenario(
        "registered", "pass", "registered", BASE, {**AGENT_ONLY, "semver": "2.0.0"}
    ),
    "by_hash": Scenario(
        "registered", "pass", "registered", BASE, {**AGENT_ONLY, "config_hash": HASH_A}
    ),
    "semver_hash_mismatch": Scenario(
        "registered",
        "fail",
        "config_hash_mismatch",
        BASE,
        {**AGENT_ONLY, "semver": "2.0.0", "config_hash": HASH_B},
    ),
    "version_not_found": Scenario(
        "registered", "fail", "version_not_found", BASE, {**AGENT_ONLY, "semver": "3.0.0"}
    ),
    "ambiguous": Scenario(
        "registered",
        "fail",
        "ambiguous_version",
        (*BASE, version(VERSION_A1)),
        {**AGENT_ONLY, "semver": "2.0.0"},
    ),
    "truncated": Scenario(
        "registered",
        "unknown",
        "lookup_truncated",
        BASE,
        {**AGENT_ONLY, "semver": "3.0.0"},
        truncate_versions=True,
    ),
    "catalog_down": Scenario(
        "registered", "unknown", "catalog_unavailable", BASE, catalog=UnavailableReader()
    ),
    "registered_error": Scenario(
        "registered", "unknown", "check_error", BASE, patch=_raise_registered
    ),
    # approved
    "approved": Scenario("approved", "pass", "approved", BASE),
    "pending": Scenario("approved", "fail", "approval_pending", (version(approval="pending"),)),
    "rejected": Scenario("approved", "fail", "approval_rejected", (version(approval="rejected"),)),
    "suspended": Scenario(
        "approved", "fail", "approval_suspended", (version(approval="suspended"),)
    ),
    "required": Scenario(
        "approved",
        "fail",
        "approval_required",
        (version(approval=None),),
        approvals=InMemoryApprovalReader("required"),
    ),
    "not_required": Scenario(
        "approved",
        "not_applicable",
        "approval_not_required",
        (version(approval="not_required"),),
        approvals=InMemoryApprovalReader("not_required"),
    ),
    "rule_unknown": Scenario(
        "approved",
        "unknown",
        "approval_rule_unavailable",
        (version(approval=None),),
        approvals=InMemoryApprovalReader("unknown"),
    ),
    "approval_plane_down": Scenario(
        "approved",
        "unknown",
        "policy_plane_unavailable",
        (version(approval=None),),
        approvals=UnavailableReader(),
    ),
    "approval_no_plane": Scenario(
        "approved", "unknown", "policy_plane_unavailable", (version(approval=None),), approvals=0
    ),
    "approval_error": Scenario(
        "approved", "unknown", "check_error", (version(approval=None),), approvals=_Boom()
    ),
    "agent_only_approval": Scenario(
        "approved", "unknown", "version_not_specified", BASE, AGENT_ONLY
    ),
    "approval_missing": Scenario("approved", "not_applicable", "not_registered", ()),
    # policy_clean
    "clean": Scenario("policy_clean", "pass", "no_open_violations", BASE),
    "low_only": Scenario(
        "policy_clean", "pass", "no_open_violations", BASE, violations=_violations("low", "medium")
    ),
    "high": Scenario(
        "policy_clean", "fail", "open_violations", BASE, violations=_violations("high")
    ),
    "min_low": Scenario(
        "policy_clean",
        "fail",
        "open_violations",
        BASE,
        violations=_violations("low"),
        settings=CheckSettings(min_severity="low"),
    ),
    "policy_truncated": Scenario(
        "policy_clean",
        "unknown",
        "violations_truncated",
        BASE,
        violations=_violations("low", truncated=True),
    ),
    "policy_down": Scenario(
        "policy_clean", "unknown", "policy_plane_unavailable", BASE, violations=UnavailableReader()
    ),
    "policy_no_plane": Scenario(
        "policy_clean", "unknown", "policy_plane_unavailable", BASE, violations=0
    ),
    "policy_error": Scenario("policy_clean", "unknown", "check_error", BASE, violations=_Boom()),
    "policy_missing": Scenario("policy_clean", "not_applicable", "not_registered", ()),
    # risk_assessed
    "risk_ok": Scenario("risk_assessed", "pass", "risk_recorded", BASE, risk=_risk()),
    "no_system": Scenario("risk_assessed", "fail", "no_ai_system", BASE),
    "draft_system": Scenario(
        "risk_assessed", "fail", "no_ai_system", BASE, risk=_risk(state="draft")
    ),
    "no_tier": Scenario("risk_assessed", "fail", "no_risk_determination", BASE, risk=_risk(None)),
    "tier_needs_assessment": Scenario(
        "risk_assessed",
        "fail",
        "assessment_not_approved",
        BASE,
        risk=_risk("high"),
        settings=CheckSettings(required_assessment_tiers=frozenset({"high"})),
    ),
    "tier_assessed": Scenario(
        "risk_assessed",
        "pass",
        "risk_recorded",
        BASE,
        risk=_risk("high", approved=True),
        settings=CheckSettings(required_assessment_tiers=frozenset({"high"})),
    ),
    "risk_down": Scenario(
        "risk_assessed", "unknown", "risk_register_unavailable", BASE, risk=UnavailableReader()
    ),
    "risk_error": Scenario("risk_assessed", "unknown", "check_error", BASE, risk=_Boom()),
    "risk_missing": Scenario("risk_assessed", "not_applicable", "not_registered", ()),
    # safety_evaluated
    "safety_unknown": Scenario("safety_evaluated", "unknown", "safety_records_unavailable", BASE),
    "safety_ok": Scenario(
        "safety_evaluated",
        "pass",
        "safety_evaluated",
        BASE,
        safety=InMemorySafetyReader({VERSION_A}),
    ),
    "safety_none": Scenario(
        "safety_evaluated", "fail", "no_safety_evaluation", BASE, safety=InMemorySafetyReader()
    ),
    "safety_error": Scenario("safety_evaluated", "unknown", "check_error", BASE, safety=_Boom()),
    "safety_missing": Scenario("safety_evaluated", "not_applicable", "not_registered", ()),
}


def _run(s: Scenario) -> dict[str, tuple[str, str]]:
    catalog = InMemoryCatalogReader(truncate_versions=s.truncate_versions)
    catalog.add(*s.entities)
    checker = RegistrationChecker(
        s.catalog if s.catalog is not None else catalog,
        settings=s.settings,
        approvals=None if s.approvals == 0 else (s.approvals or InMemoryApprovalReader()),
        violations=None if s.violations == 0 else (s.violations or InMemoryViolationReader()),
        risk=s.risk or InMemoryRiskReader(),
        safety=s.safety,
        id_factory=lambda: "chk-test",
    )
    if s.patch is not None:
        s.patch(checker)
    response = asyncio.run(checker.check(CI, request(**(s.req or {})), now=NOW))
    assert [c.check for c in response.checks] == [
        "registered",
        "approved",
        "policy_clean",
        "risk_assessed",
        "safety_evaluated",
    ]
    return statuses(response)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario(name: str) -> None:
    s = SCENARIOS[name]
    assert _run(s)[s.check] == (s.status, s.reason)


def test_every_reason_code_has_a_scenario() -> None:
    covered: dict[str, set[str]] = {}
    for s in SCENARIOS.values():
        covered.setdefault(s.check, set()).add(s.reason)
    for check, codes in REASON_CODES.items():
        assert covered.get(check, set()) == set(codes), check


def test_every_status_is_reached() -> None:
    assert {s.status for s in SCENARIOS.values()} >= {"pass", "fail", "not_applicable", "unknown"}


def test_a_clean_registered_version_passes_with_exit_zero() -> None:
    checker = RegistrationChecker(
        _catalog(),
        approvals=InMemoryApprovalReader(),
        violations=InMemoryViolationReader(),
        risk=_risk(),
        id_factory=lambda: "chk-test",
    )
    response = asyncio.run(checker.check(CI, request(config_hash=HASH_A), now=NOW))
    assert (response.result, response.exit_code) == ("warn", 0)  # safety reports unknown
    assert response.check_id.root == "chk-test"
    assert response.decided_at.root.startswith("2026-12-20T12:00:00")
    registered = response.checks[0]
    assert registered.evidence_ref is not None and registered.evidence_ref.root == VERSION_A


def _catalog() -> InMemoryCatalogReader:
    catalog = InMemoryCatalogReader()
    catalog.add(*BASE)
    return catalog


def test_check_ids_are_slugs_and_unique() -> None:
    checker = RegistrationChecker(_catalog())
    first = asyncio.run(checker.check(CI, request(), now=NOW)).check_id.root
    second = asyncio.run(checker.check(CI, request(), now=NOW)).check_id.root
    assert first != second and first.startswith("chk-")
