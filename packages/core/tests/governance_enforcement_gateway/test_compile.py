"""PRP-112 item 2: compile a published policy and a gateway binding into a typed plan."""

from __future__ import annotations

import pytest
from neurosphere_core.errors import CapabilityUnavailableError, InvalidSchemaError
from neurosphere_core.governance.enforcement.gateway import (
    ALLOW_LIST_EMPTY,
    BINDING_NOT_ENFORCE,
    BINDING_NOT_GATEWAY,
    BINDING_STILL_ENFORCED,
    CANARY_REQUIRED,
    DEPLOYMENT_NAME_INVALID,
    DEPLOYMENT_OUT_OF_SCOPE,
    GATEWAY_TARGET_REQUIRED,
    GOVERNMENT_AUDIT_ONLY,
    MAX_PRODUCTS,
    NO_OWNED_PRODUCTS,
    POLICY_MISMATCH,
    POLICY_NOT_PUBLISHED,
    RULE_KIND_NOT_GATEWAY,
    GatewayEnforcementPlan,
    OwnedProduct,
    compile_binding,
)
from pydantic import ValidationError

from .gov_gateway_support import (
    BINDING_ID,
    CUSTOMER,
    DEPLOY_A,
    DEPLOY_B,
    GATEWAY_ID,
    GRANT_1,
    GRANT_2,
    allow_rule,
    binding,
    owned,
    policy,
)


def _reason(exc: pytest.ExceptionInfo[Exception]) -> str | None:
    return getattr(exc.value, "reason", None)


def test_canary_apply_plan_targets_one_product() -> None:
    plan = compile_binding(policy(), binding(), owned(GRANT_2, GRANT_1))
    assert plan.stage == "apply"
    assert plan.rollout == "canary"
    assert [p.grant_id for p in plan.products] == [GRANT_1]
    assert plan.gateway_id == GATEWAY_ID
    assert plan.binding_id == BINDING_ID
    assert plan.binding_target.endswith(f":enforcement_binding:{BINDING_ID}")
    assert plan.allowed_deployments == ("chat-prod",)
    assert plan.allowed_deployment_ids == (DEPLOY_A,)
    assert [m.model_name for m in plan.allowed_models] == ["gpt-4o"]


def test_plan_is_deterministic_for_the_same_inputs() -> None:
    rules = [allow_rule([DEPLOY_B, DEPLOY_A])]
    products = owned(GRANT_1, GRANT_2)
    one = compile_binding(policy(rules), binding(), products, rollout="canary")
    two = compile_binding(policy(rules), binding(), products[::-1], rollout="canary")
    assert one == two
    assert one.allowed_deployments == ("chat-prod", "gpt-4o-prod")


def test_all_needs_an_earlier_apply_and_widens_to_every_product() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(), owned(GRANT_1, GRANT_2), rollout="all")
    assert _reason(exc) == CANARY_REQUIRED
    plan = compile_binding(
        policy(), binding(), owned(GRANT_1, GRANT_2), rollout="all", records=["apply-1"]
    )
    assert [p.grant_id for p in plan.products] == [GRANT_1, GRANT_2]
    assert plan.records == ("apply-1",)


@pytest.mark.parametrize("mode", ["audit", "off"])
def test_apply_refused_unless_enforce(mode: str) -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(mode=mode), owned(GRANT_1))
    assert _reason(exc) == BINDING_NOT_ENFORCE


def test_remove_needs_audit_or_off_and_records() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(), owned(GRANT_1), stage="remove", records=["a-1"])
    assert _reason(exc) == BINDING_STILL_ENFORCED
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(mode="audit"), owned(), stage="remove")
    assert _reason(exc) == "nothing_to_remove"
    plan = compile_binding(
        policy(), binding(mode="audit"), owned(), stage="remove", records=["a-1", "a-2"]
    )
    assert plan.stage == "remove"
    assert plan.records == ("a-1", "a-2")
    assert plan.products == ()


def test_non_model_allow_list_kinds_are_refused() -> None:
    residency = {
        "rule_id": "geo",
        "kind": "residency",
        "severity": None,
        "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
        "params": {"allowed_geographies": ["united_states"], "allowed_regions": []},
    }
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy([allow_rule(), residency]), binding(), owned(GRANT_1))
    assert _reason(exc) == RULE_KIND_NOT_GATEWAY


def test_binding_point_and_target_are_checked() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(point="sdk"), owned(GRANT_1))
    assert _reason(exc) == BINDING_NOT_GATEWAY
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(target=None), owned(GRANT_1))
    assert _reason(exc) == GATEWAY_TARGET_REQUIRED
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(target=None), owned(GRANT_1), gateway_id="gw-x")
    assert _reason(exc) == GATEWAY_TARGET_REQUIRED
    other = "gw-" + "b" * 32
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(), owned(GRANT_1), gateway_id=other)
    assert _reason(exc) == GATEWAY_TARGET_REQUIRED


def test_a_binding_without_target_compiles_for_the_named_gateway() -> None:
    """The PRP-105 lifecycle creates gateway bindings without a target: the caller names one."""
    plan = compile_binding(policy(), binding(target=None), owned(GRANT_1), gateway_id=GATEWAY_ID)
    assert plan.gateway_id == GATEWAY_ID
    assert compile_binding(policy(), binding(), owned(GRANT_1), gateway_id=GATEWAY_ID) is not None


def test_policy_must_match_and_be_published() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(
            policy(domain="commercial:acme:neurosphere:domain:other"), binding(), owned(GRANT_1)
        )
    assert _reason(exc) == POLICY_MISMATCH
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(status="draft"), binding(), owned(GRANT_1))
    assert _reason(exc) == POLICY_NOT_PUBLISHED


def test_government_is_audit_only() -> None:
    with pytest.raises(CapabilityUnavailableError) as exc:
        compile_binding(
            policy(cloud="government"),
            binding(cloud="government"),
            owned(GRANT_1),
        )
    assert _reason(exc) == GOVERNMENT_AUDIT_ONLY


def test_allowed_deployments_intersect_across_rules() -> None:
    rules = [allow_rule([DEPLOY_A, DEPLOY_B], rule_id="r1"), allow_rule([DEPLOY_B], rule_id="r2")]
    plan = compile_binding(policy(rules), binding(), owned(GRANT_1))
    assert plan.allowed_deployments == ("gpt-4o-prod",)
    disjoint = [allow_rule([DEPLOY_A], rule_id="r1"), allow_rule([DEPLOY_B], rule_id="r2")]
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(disjoint), binding(), owned(GRANT_1))
    assert _reason(exc) == ALLOW_LIST_EMPTY


def test_models_only_rule_cannot_be_enforced_at_the_gateway() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy([allow_rule([])]), binding(), owned(GRANT_1))
    assert _reason(exc) == ALLOW_LIST_EMPTY


def test_deployments_outside_scope_or_grammar_are_refused() -> None:
    other = "commercial:other:foundry:model_deployment:chat"
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy([allow_rule([other])]), binding(), owned(GRANT_1))
    assert _reason(exc) == DEPLOYMENT_OUT_OF_SCOPE
    weird = f"commercial:{CUSTOMER}:foundry:model_deployment:eastus2/_hidden"
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy([allow_rule([weird])]), binding(), owned(GRANT_1))
    assert _reason(exc) == DEPLOYMENT_NAME_INVALID


def test_apply_without_owned_products_is_refused() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(), [])
    assert _reason(exc) == NO_OWNED_PRODUCTS


def test_lists_are_bounded() -> None:
    many = [
        OwnedProduct(grant_id=f"commercial:{CUSTOMER}:neurosphere:grant:g{i:03d}", apply_record="a")
        for i in range(MAX_PRODUCTS + 1)
    ]
    with pytest.raises(InvalidSchemaError) as exc:
        compile_binding(policy(), binding(), many, rollout="all", records=["a-1"])
    assert _reason(exc) == "too_many_products"


@pytest.mark.parametrize(
    "bad",
    ['chat"prod', "chat prod", "chat\\prod", "chat{prod}", "-chat", "chat'prod", "a" * 65],
)
def test_plan_refuses_unsafe_deployment_names(bad: str) -> None:
    plan = compile_binding(policy(), binding(), owned(GRANT_1))
    data = plan.model_dump(mode="json")
    data["allowed_deployments"] = [bad]
    with pytest.raises(ValidationError):
        GatewayEnforcementPlan.model_validate(data)
