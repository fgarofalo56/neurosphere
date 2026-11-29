"""PRP-108 registration routes and server-only prerequisite regression tests."""

import asyncio
from datetime import timedelta

import pytest
from neurosphere_api.actions.models import DraftIntentBody
from neurosphere_api.actions.service import ActionApi
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.catalog.approval import RegistrationCheck
from pydantic import ValidationError
from runtime_planes.planes_helpers import ALICE, FINANCE  # pyright: ignore[reportMissingImports]

from .test_write_targets_builder import (
    INTENTS,
    _agent_version_doc,
    _checks,
    compose_stack,
    executor_scope,
)


@pytest.fixture(autouse=True)
def approval_environment(monkeypatch):
    from . import test_write_targets_builder as support

    support._env.__wrapped__(monkeypatch)  # pyright: ignore[reportAttributeAccessIssue]


async def seed_registration_policy(stack, mode):
    from neurosphere_core.governance.policy.lifecycle import LifecycleAuditContext

    from .test_write_targets_builder import _policy_draft

    plane = stack.governance()
    raw = _policy_draft("registration-item-five", all_kinds=True)
    raw["rules"] = [r for r in raw["rules"] if r["kind"] == "required_approval"]
    raw["rules"][0]["params"] = {"entity_types": ["agent_version"], "block_activation": True}
    draft = await plane.policies.create_draft(raw)
    outcome = await plane.lifecycle.publish(
        "registration-item-five",
        1,
        expected_etag=draft.etag,
        audit_ctx=LifecycleAuditContext(
            scope=executor_scope(),
            correlation_id="corr-seed-item-five",
            intent_id="00000000-0000-4000-8000-000000000005",
        ),
    )
    if mode == "enforce":
        binding = next(b for b in outcome.bindings if b.binding.point.root == "registration")
        await plane.bindings.set_mode(
            executor_scope().customer_id,
            binding.binding.binding_id.root,
            mode,
            if_match=binding.etag,
            updated_by=raw["created_by"],
        )
    plane.decider.invalidate()


@pytest.mark.parametrize("mode", ["audit", "enforce"])
def test_submit_registration_block_activation_follows_binding_mode(mode):
    stack = compose_stack()
    entity = asyncio.run(seed_version(stack))
    with stack.composed.client() as client:
        asyncio.run(seed_registration_policy(stack, mode))
        response = client.post(
            f"/api/v1/catalog/approvals/domains/{FINANCE}/agent-versions/{entity.id}/submit",
            json={"idempotency_key": "synthetic-block-registration-item-five"},
            headers=stack.composed.auth(ALICE),
        )
        assert response.status_code == (422 if mode == "enforce" else 201), response.text
        if mode == "enforce":
            assert "registration_blocked" in response.text
        else:
            assert _checks(response.json())["registration_required_approval"]["status"] == "warning"


async def seed_version(stack):
    return await stack.catalog.create_entity(executor_scope(), _agent_version_doc())


def test_submit_retains_server_results_through_generic_validation_and_never_writes_entity():
    stack = compose_stack()
    entity = asyncio.run(seed_version(stack))
    base = f"/api/v1/catalog/approvals/domains/{FINANCE}/agent-versions/{entity.id}"
    with stack.composed.client() as client:
        response = client.post(
            base + "/submit",
            json={"idempotency_key": "synthetic-registration-item-five"},
            headers=stack.composed.auth(ALICE),
        )
        assert response.status_code == 201, response.text
        draft = response.json()
        checks = _checks(draft)
        assert len(checks) == 3
        intent_id = draft["intent"]["intent_id"]
        validated = client.post(
            f"{INTENTS}/{intent_id}/validate", headers=stack.composed.auth(ALICE)
        )
        assert validated.status_code == 200, validated.text
        assert set(checks) <= set(_checks(validated.json()))
        assert _checks(validated.json())["target_dry_run"]["status"] == "passed"
        status = client.get(base, headers=stack.composed.auth(ALICE))
        assert status.status_code == 200, status.text
        assert status.json()["approval"]["state"] == "not_required"
        assert status.json()["open_intent"]["intent"]["intent_id"] == intent_id
        assert status.json()["effect"] == "neurosphere_state"
        pending = client.get(
            f"/api/v1/catalog/approvals/domains/{FINANCE}/pending",
            headers=stack.composed.auth(ALICE),
        )
        assert pending.status_code == 200
        assert len(pending.json()["items"]) == 1
    stored = asyncio.run(stack.catalog.get_entity(executor_scope(), entity.id))
    assert isinstance(stored, AgentVersion)
    assert stored.etag == entity.etag
    assert stored.approval is None


def test_public_draft_body_cannot_forge_server_checks():
    from neurosphere_core.actions.platform_control import agent_version_target, build_approve_diff

    entity = _agent_version_doc()
    body = DraftIntentBody(
        action_kind="agent_version_approve",
        target=agent_version_target(entity),
        target_version=entity.etag.root,
        proposed_diff=build_approve_diff("draft"),
        idempotency_key="synthetic-forged-registration-item-five",
    ).model_dump(mode="json")
    body["prerequisite_results"] = [{"status": "passed"}]
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        DraftIntentBody.model_validate(body)
    assert "prerequisite_results" not in DraftIntentBody.model_json_schema()["properties"]


def test_suspend_copies_canonical_evidence_and_refuses_out_of_scope():
    stack = compose_stack()
    entity = asyncio.run(seed_version(stack))
    url = f"/api/v1/catalog/approvals/domains/{FINANCE}/agent-versions/{entity.id}/suspend"
    with stack.composed.client() as client:
        from neurosphere_contracts.actions.v1.target_ref import TargetRef
        from neurosphere_contracts.policy.v1.policy_violation import PolicyViolationEvidence
        from neurosphere_core.governance.policy.store import ViolationObservation, dedup_key

        plane = stack.governance()
        observation = ViolationObservation(
            cloud="commercial",
            customer_id=executor_scope().customer_id,
            domain_id=FINANCE,
            policy_id="registration-item-five",
            policy_version=1,
            rule_id="required-approval",
            rule_kind="required_approval",
            severity="high",
            subject=TargetRef(canonical_id=entity.id, entity_type="agent_version"),
            evidence_class="registration",
            evidence=(
                PolicyViolationEvidence.model_validate(
                    {
                        "evidence_kind": "catalog_entity",
                        "ref": entity.id,
                        "observed_at": "2027-01-15T08:00:00Z",
                    }
                ),
            ),
            run_id="run-item-five",
            correlation_id="corr-item-five",
        )
        observed = asyncio.run(
            plane.violations.upsert_observed(
                dedup_key("registration-item-five", "required-approval", entity.id, "registration"),
                observation,
                now=plane.clock(),
            )
        )
        canonical = (
            "commercial:"
            + executor_scope().customer_id
            + ":neurosphere:policy_violation:"
            + observed.stored.violation.violation_id.root
        )
        body = {
            "idempotency_key": "synthetic-suspend-item-five",
            "reason_code": "policy_violation",
            "evidence": [canonical],
        }
        response = client.post(url, json=body, headers=stack.composed.auth(ALICE))
        assert response.status_code == 201, response.text
        assert response.json()["intent"]["evidence"][0]["evidence_id"] == canonical
        assert response.json()["intent"]["evidence"][0]["ref"] == canonical
        body["evidence"] = ["government:other:neurosphere:policy_violation:outside"]
        response = client.post(url, json=body, headers=stack.composed.auth(ALICE))
        assert response.status_code == 403, response.text
        assert "evidence_out_of_scope" in response.text


@pytest.mark.parametrize("operation", ["submit", "suspend"])
def test_viewer_and_wrong_domain_cannot_propose(operation):
    from runtime_planes.planes_helpers import CAROL, OPERATIONS  # pyright: ignore[reportMissingImports]

    stack = compose_stack()
    entity = asyncio.run(seed_version(stack))
    body = {"idempotency_key": "synthetic-denied-registration-item-five"}
    if operation == "suspend":
        body["reason_code"] = "policy_violation"
    with stack.composed.client() as client:
        base = f"/api/v1/catalog/approvals/domains/{FINANCE}/agent-versions/{entity.id}/{operation}"
        denied = client.post(base, json=body, headers=stack.composed.auth(CAROL))
        assert denied.status_code == 403, denied.text
        wrong_domain = client.post(
            base.replace(FINANCE, OPERATIONS, 1), json=body, headers=stack.composed.auth(ALICE)
        )
        assert wrong_domain.status_code == 403, wrong_domain.text


async def test_core_validation_cannot_drop_or_replace_server_checks():
    from neurosphere_contracts.actions.v1.action_intent import PrerequisiteResult
    from neurosphere_core.actions import ActionCaller, IntentKey
    from neurosphere_core.actions.platform_control import agent_version_target, build_approve_diff

    stack = compose_stack()
    entity = await seed_version(stack)
    with stack.composed.client():
        plane = stack.action_plane()
        scope = executor_scope()
        result = PrerequisiteResult.model_validate(
            {
                "check_id": "registration_required_owner",
                "status": "warning",
                "detail": "mode=audit",
                "evaluated_at": "2026-01-01T00:00:00Z",
                "evidence_ids": [],
            }
        )
        body = DraftIntentBody(
            action_kind="agent_version_approve",
            target=agent_version_target(entity),
            target_version=entity.etag.root,
            proposed_diff=build_approve_diff("draft"),
            idempotency_key="synthetic-core-retain-item-five",
        )
        view, _ = await ActionApi(plane).draft(
            scope, FINANCE, body, "corr-core-retain", prerequisite_results=[result]
        )
        key = IntentKey(scope.customer_id, FINANCE, view.intent.intent_id.root)
        caller = ActionCaller.from_scope(scope, correlation_id="corr-core-retain", channel="rest")
        forged = result.model_copy(update={"status": "passed"})
        stored = await plane.actions.record_validation(key, caller, [forged], now=plane.now())
        assert stored.intent.prerequisite_results[0].status == "warning"


async def test_stale_registration_checks_fail_validation_without_losing_results():
    stack = compose_stack()
    entity = await seed_version(stack)
    with stack.composed.client():
        plane = stack.action_plane()
        scope = executor_scope()
        results = await RegistrationCheck(stack.governance().decider).run(
            scope, entity, now=plane.now() - timedelta(seconds=61)
        )
        from neurosphere_core.actions import IntentKey
        from neurosphere_core.actions.platform_control import (
            agent_version_target,
            build_approve_diff,
        )

        body = DraftIntentBody(
            action_kind="agent_version_approve",
            target=agent_version_target(entity),
            target_version=entity.etag.root,
            proposed_diff=build_approve_diff("draft"),
            idempotency_key="synthetic-stale-registration-item-five",
        )
        api = ActionApi(plane)
        view, _ = await api.draft(
            scope, FINANCE, body, "corr-item-five", prerequisite_results=results.results
        )
        validated = await api.validate(
            scope,
            IntentKey(scope.customer_id, FINANCE, view.intent.intent_id.root),
            "corr-item-five",
        )
        assert validated.intent.state.root == "failed"
        assert "registration_checks_stale" in {
            r.check_id for r in validated.intent.prerequisite_results
        }
