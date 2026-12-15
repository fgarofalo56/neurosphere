"""Issue 540: a deployment owner (steward + admin + auditor on every domain) still needs a second
person. Self-approval is pinned for every review kind, whatever a stored review policy says,
and an already stored ``false`` is read as ``true`` (migration safe), never a crash.
"""

from __future__ import annotations

import pytest
from neurosphere_contracts.admin.v1.review_policy_document import ReviewPolicyDocument
from neurosphere_core.admin.platform import (
    LoadableReviewPolicyRegistry,
    policies_from_document,
    validate_review_policy,
)
from neurosphere_core.admin.platform.review_policy import StoredPolicies
from neurosphere_core.auth.scope.permissions import Permission
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError
from neurosphere_core.hitl import ReviewPolicy
from neurosphere_core.hitl.policy import default_policies

from .hitl_helpers import (
    CHECKER,
    CHECKER_ID,
    CONFIRMATION,
    DOMAIN,
    EDGE,
    MAKER,
    MAKER_ID,
    SCOPE_HASH,
    T0,
    build,
    open_maker_checker,
)

OWNER_PERMISSIONS = {
    Permission.ACTION_APPROVE,
    Permission.CATALOG_CURATE,
    Permission.AUDIT_READ,
    Permission.DATA_READ,
}
INSIGHT_KINDS = ("relationship", "evaluation_dispute", "recommendation", "policy_exception")


def _hostile_registry() -> LoadableReviewPolicyRegistry:
    """Every stored review kind allows self-approval (a pre-pin or tampered document)."""
    defaults = {
        kind: policy.model_copy(update={"self_approval_forbidden": False})
        for kind, policy in default_policies().items()
    }
    registry = LoadableReviewPolicyRegistry()
    registry.load(StoredPolicies(kind_defaults=defaults, action_overrides={}))
    return registry


@pytest.mark.parametrize("kind", INSIGHT_KINDS)
async def test_owner_cannot_approve_their_own_insight_item(kind: str) -> None:
    harness = build(
        grants={MAKER_ID: set(OWNER_PERMISSIONS), CHECKER_ID: set(OWNER_PERMISSIONS)},
        policies=_hostile_registry(),
    )
    item = await harness.service.open_item(
        kind=kind,  # type: ignore[arg-type]
        customer_id="contoso",
        domain_id=DOMAIN,
        subject_ref=EDGE,
        now=T0,
        correlation_id="corr-owner-open",
        maker_principal_id=MAKER_ID,
        maker=MAKER,
        opened_by=MAKER,
        scope_hash=SCOPE_HASH,
        channel="rest",
    )
    with pytest.raises(ForbiddenError) as caught:
        await harness.service.decide(
            item.item_id,
            MAKER_ID,
            MAKER,
            "approved",
            "own",
            None,
            T0,
            "corr-own",
            scope_hash=SCOPE_HASH,
        )
    assert caught.value.reason == "self_approval_forbidden"
    decision = await harness.service.decide(
        item.item_id,
        CHECKER_ID,
        CHECKER,
        "approved",
        "second",
        None,
        T0,
        "corr-2nd",
        scope_hash=SCOPE_HASH,
    )
    assert decision.self_approval_allowed is False


async def test_owner_cannot_approve_their_own_action_intent_item() -> None:
    harness = build(
        grants={MAKER_ID: set(OWNER_PERMISSIONS), CHECKER_ID: set(OWNER_PERMISSIONS)},
        policies=_hostile_registry(),
    )
    item = await open_maker_checker(harness, action_kind="tag_update")
    with pytest.raises(ForbiddenError) as caught:
        await harness.service.decide(
            item.item_id,
            MAKER_ID,
            MAKER,
            "approved",
            "own",
            CONFIRMATION,
            T0,
            "corr-own",
            scope_hash=SCOPE_HASH,
        )
    assert caught.value.reason == "self_approval_forbidden"


def _document(*, insight_forbidden: bool) -> ReviewPolicyDocument:
    def settings(permission: str, forbidden: bool) -> dict[str, object]:
        return {
            "self_approval_forbidden": forbidden,
            "approver_permission": permission,
            "assignment_timeout_seconds": 14400,
            "sla_seconds": 3600,
            "escalation_step_seconds": 7200,
            "max_escalations": 3,
            "expiry_seconds": 259200,
        }

    return ReviewPolicyDocument.model_validate(
        {
            "schema_version": "1.0.0",
            "policy_version": "owner-pin-1",
            "kind_defaults": [
                {"review_kind": "maker_checker", "policy": settings("action.approve", True)},
                {
                    "review_kind": "relationship",
                    "policy": settings("catalog.curate", insight_forbidden),
                },
            ],
            "action_overrides": [],
        }
    )


def test_writing_self_approval_allowed_for_an_insight_kind_is_refused() -> None:
    with pytest.raises(InvalidSchemaError) as caught:
        validate_review_policy(_document(insight_forbidden=False))
    assert caught.value.reason == "self_approval_pinned"
    validate_review_policy(_document(insight_forbidden=True))


def test_an_existing_stored_false_loads_and_is_read_as_true() -> None:
    stored = policies_from_document(_document(insight_forbidden=False))  # read path: no crash
    registry = LoadableReviewPolicyRegistry()
    registry.load(stored)
    assert registry.resolve("relationship").self_approval_forbidden is True
    assert registry.resolve("relationship", "any_action").self_approval_forbidden is True


def test_the_stored_flag_is_not_otherwise_changed() -> None:
    relaxed = ReviewPolicy(
        approver_permission=Permission.CATALOG_CURATE, self_approval_forbidden=False
    )
    registry = LoadableReviewPolicyRegistry()
    registry.load(StoredPolicies(kind_defaults={"relationship": relaxed}, action_overrides={}))
    resolved = registry.resolve("relationship")
    assert resolved.approver_permission is Permission.CATALOG_CURATE
    assert resolved.self_approval_forbidden is True
