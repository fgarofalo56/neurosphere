"""PRP-112 item 2: the ``gateway_policy_apply`` diff grammar and its strict parser."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.governance.enforcement.gateway import (
    BAD_GATEWAY_ENFORCEMENT_DIFF,
    GATEWAY_ENFORCEMENT_PATH,
    apply_diff,
    compile_binding,
    parse_apply_diff,
)

from .gov_gateway_support import GRANT_1, binding, owned, policy


def _plan() -> Any:
    return compile_binding(policy(), binding(), owned(GRANT_1))


def _diff(*ops: tuple[str, str, Any]) -> ProposedDiff:
    return ProposedDiff(
        format="json_patch",
        operations=[PatchOperation(op=o, path=p, value=v) for o, p, v in ops],  # type: ignore[arg-type]
    )


def test_round_trip() -> None:
    plan = _plan()
    diff = apply_diff(plan)
    assert [(op.op, op.path) for op in diff.operations] == [("replace", GATEWAY_ENFORCEMENT_PATH)]
    assert parse_apply_diff(diff) == plan


def test_a_leading_plan_digest_test_is_accepted() -> None:
    plan = _plan()
    value = plan.model_dump(mode="json")
    diff = _diff(("test", "/plan_digest", "d" * 64), ("replace", GATEWAY_ENFORCEMENT_PATH, value))
    assert parse_apply_diff(diff) == plan


@pytest.mark.parametrize(
    "ops",
    [
        [("add", GATEWAY_ENFORCEMENT_PATH, "PLAN")],
        [("replace", "/other", "PLAN")],
        [
            ("replace", GATEWAY_ENFORCEMENT_PATH, "PLAN"),
            ("replace", GATEWAY_ENFORCEMENT_PATH, "PLAN"),
        ],
        [("replace", "/plan_digest", "x"), ("replace", GATEWAY_ENFORCEMENT_PATH, "PLAN")],
        [("replace", GATEWAY_ENFORCEMENT_PATH, "not an object")],
        [("replace", GATEWAY_ENFORCEMENT_PATH, {"binding_id": "nope"})],
    ],
)
def test_anything_else_is_refused(ops: list[tuple[str, str, Any]]) -> None:
    value = _plan().model_dump(mode="json")
    concrete = [(o, p, value if v == "PLAN" else v) for o, p, v in ops]
    with pytest.raises(InvalidSchemaError) as exc:
        parse_apply_diff(_diff(*concrete))
    assert exc.value.reason == BAD_GATEWAY_ENFORCEMENT_DIFF


def test_an_injected_xml_string_cannot_pass_the_parser() -> None:
    value = _plan().model_dump(mode="json")
    value["allowed_deployments"] = ['x" /><set-backend-service base-url="https://evil']
    with pytest.raises(InvalidSchemaError):
        parse_apply_diff(_diff(("replace", GATEWAY_ENFORCEMENT_PATH, value)))
