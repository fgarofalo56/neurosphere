"""PRP-129 criterion 3 (pure part): a foreign, cross-cloud or out-of-scope id answers exactly
like a missing one, after the same single lookup, and nothing visible leaks."""

from __future__ import annotations

import asyncio

import pytest
from neurosphere_core.governance.checks import RegistrationChecker, check_domains
from neurosphere_core.governance.checks.memory import (
    InMemoryApprovalReader,
    InMemoryCatalogReader,
    InMemoryRiskReader,
    InMemoryViolationReader,
)

from .checks_world import (
    AGENT_A,
    AGENT_B,
    AUDITOR,
    CI,
    CI_B,
    DOMAIN_A,
    DOMAIN_B,
    GOV_VERSION,
    MISSING,
    NOW,
    OTHER_CUSTOMER,
    VERSION_A,
    VERSION_B,
    agent,
    make_scope,
    request,
    version,
)


def _checker() -> tuple[RegistrationChecker, InMemoryCatalogReader]:
    catalog = InMemoryCatalogReader()
    catalog.add(
        agent(),
        version(),
        agent(AGENT_B, DOMAIN_B),
        version(VERSION_B, AGENT_B, DOMAIN_B),
        version(
            OTHER_CUSTOMER,
            "commercial:globex:foundry:agent:triage-bot",
            "commercial:globex:catalog:domain:a",
        ),
        version(
            GOV_VERSION,
            "government:acme:foundry:agent:triage-bot",
            "government:acme:catalog:domain:a",
        ),
    )
    checker = RegistrationChecker(
        catalog,
        approvals=InMemoryApprovalReader(),
        violations=InMemoryViolationReader(),
        risk=InMemoryRiskReader(),
        id_factory=lambda: "chk-test",
    )
    return checker, catalog


def _answer(scope, req) -> tuple[str, list[tuple[str, str, str, object]], list[str]]:  # type: ignore[no-untyped-def]
    checker, catalog = _checker()
    response = asyncio.run(checker.check(scope, req, now=NOW))
    body = response.model_dump(mode="json")
    body.pop("decided_at")
    rows = [(c["check"], c["status"], c["reason_code"], c["evidence_ref"]) for c in body["checks"]]
    return f"{body['result']}/{body['exit_code']}", rows, catalog.calls


MISSING_ANSWER = _answer(CI, request(agent_version_id=MISSING))


@pytest.mark.parametrize(
    "case",
    [
        "other_domain",
        "other_customer",
        "other_cloud",
        "agent_in_other_domain",
        "version_of_other_agent",
        "auditor_without_permission",
        "expired_assignment",
        "agent_seen_by_other_domain_viewer",
    ],
)
def test_foreign_ids_answer_like_missing(case: str) -> None:
    expired = make_scope("f", [("viewer", [DOMAIN_A])], expires="2026-01-01T00:00:00Z")
    scope, req = {
        "other_domain": (CI, request(agent_version_id=VERSION_B)),
        "other_customer": (CI, request(agent_version_id=OTHER_CUSTOMER)),
        "other_cloud": (CI, request(agent_version_id=GOV_VERSION)),
        "agent_in_other_domain": (CI, request(agent_id=AGENT_B, agent_version_id=None)),
        "version_of_other_agent": (CI, request(agent_id=AGENT_B, agent_version_id=VERSION_A)),
        "auditor_without_permission": (AUDITOR, request()),
        "expired_assignment": (expired, request()),
        "agent_seen_by_other_domain_viewer": (
            CI_B,
            request(agent_id=AGENT_A, agent_version_id=None),
        ),
    }[case]
    assert _answer(scope, req) == MISSING_ANSWER


def test_the_missing_answer_is_constant_and_reveals_nothing() -> None:
    result, rows, calls = MISSING_ANSWER
    assert result == "fail/1"
    assert rows[0] == ("registered", "fail", "not_registered", None)
    assert all(r[1:] == ("not_applicable", "not_registered", None) for r in rows[1:])
    assert calls == ["get"]  # one lookup, the same timing class as a found id's first step


def test_lookup_is_limited_to_registration_check_domains() -> None:
    both = make_scope("g", [("viewer", [DOMAIN_A]), ("security_auditor", [DOMAIN_B])])
    assert check_domains(both, now=NOW) == frozenset({DOMAIN_A})
    assert check_domains(AUDITOR, now=NOW) == frozenset()
    wrong_cloud = make_scope("h", [("viewer", [DOMAIN_A])], cloud="government")
    assert check_domains(wrong_cloud, now=NOW) == frozenset()


def test_evidence_ref_needs_data_read_in_the_domain() -> None:
    checker, _ = _checker()
    response = asyncio.run(checker.check(CI, request(), now=NOW))
    assert response.checks[0].evidence_ref is not None
    for c in response.checks[1:]:
        if c.evidence_ref is not None:
            assert c.evidence_ref.root == VERSION_A


def test_no_tier_name_or_text_reaches_the_response() -> None:
    from neurosphere_core.governance.checks import CheckSettings, RiskSystem

    risk = InMemoryRiskReader()
    risk.add(RiskSystem("claims", DOMAIN_A, "registered"), [AGENT_A], tier="high")
    catalog = InMemoryCatalogReader()
    catalog.add(agent(), version())
    checker = RegistrationChecker(
        catalog,
        settings=CheckSettings(required_assessment_tiers=frozenset({"high"})),
        approvals=InMemoryApprovalReader(),
        violations=InMemoryViolationReader({VERSION_A: ["critical"]}),
        risk=risk,
    )
    text = asyncio.run(checker.check(CI, request(), now=NOW)).model_dump_json()
    for leaked in ('"high"', "claims", "Support bot", "critical"):
        assert leaked not in text
