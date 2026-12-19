"""PRP-119 item 6: ``identity_entitlement`` is evaluable, so a policy using it publishes in audit.

The evaluator is discovered through PRP-105's plugin extension point (no registration line in a
shared file); this checks the API status route and the publish dry run both see it.
"""

from __future__ import annotations

import pytest
from govpolicy_api_harness import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    STEWARD,
    VIEWER,
    GovWorld,
    rule,
)

POLICY = "/domains/" + FINANCE + "/policies/support-owners"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> GovWorld:
    return GovWorld.build(monkeypatch)


def test_status_reports_identity_entitlement_as_available(world: GovWorld) -> None:
    body = world.call("GET", VIEWER, "/status").json()
    kinds = {k["kind"]: k for k in body["rule_kinds"]}
    assert kinds["identity_entitlement"] == {
        "kind": "identity_entitlement",
        "status": "available",
        "reason": None,
    }


def test_a_policy_using_it_passes_the_publish_dry_run_in_audit_mode(world: GovWorld) -> None:
    created = world.create(rules=[rule("pii-write", "identity_entitlement")])
    assert created.status_code == 201, created.text
    assert created.json()["publish_refusals"] == []
    staged = world.call(
        "POST",
        STEWARD,
        f"{POLICY}/publish",
        json={"version": 1, "idempotency_key": "govpolicy-identity-0001"},
    )
    assert staged.status_code == 201, staged.text
    assert staged.json()["intent"]["action_kind"] == "governance_policy_publish"
