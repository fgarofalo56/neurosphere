"""PRP-108 item 2, criterion 2: self-approval is pinned off for the platform-control kinds.

A stored review policy can never let the maker approve their own governance change: the
registry forces ``self_approval_forbidden`` for :data:`PINNED_NO_SELF_APPROVAL`, logs the
attempt (reason ``self_approval_pinned``), and the real decision paths refuse the maker.
Issue 540 widened the pin: every action kind and every review kind is pinned, because a
deployment owner holds several roles. Only that flag is pinned.
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.admin.v1.review_policy_document import ReviewPolicyDocument
from neurosphere_core.actions import DraftRequest
from neurosphere_core.actions.errors import SELF_APPROVAL_PROHIBITED
from neurosphere_core.actions.targets import PLATFORM_CONTROL_ACTION_KINDS
from neurosphere_core.admin.platform import LoadableReviewPolicyRegistry, policies_from_document
from neurosphere_core.admin.platform.review_policy import (
    PINNED_NO_SELF_APPROVAL,
    SELF_APPROVAL_PINNED,
    StoredPolicies,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope.permissions import Permission
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicy,
)
from neurosphere_core.hitl.policy import default_policies

_LOGGER = "neurosphere_core.admin.platform.review_policy"
_HELPER = Path(__file__).resolve().parents[1] / "actions" / "action_helpers.py"

FIVE = (
    "agent_version_approve",
    "agent_version_suspend",
    "capture_policy_change",
    "governance_policy_publish",
    "enforcement_mode_change",
)
UNPINNED = "tag_update"
CUSTOMER = "contoso"
DOMAIN = "commercial:contoso:catalog:domain:retail"
TARGET = "commercial:contoso:catalog:agent_version:agent-test-0001"
MAKER_ID = "commercial:contoso:entra:person:psn_pinmaker000001"
CHECKER_ID = "commercial:contoso:entra:person:psn_pinchecker0002"
SCOPE = "sha256:" + hashlib.sha256(b"pin-scope").hexdigest()
CONFIRMATION = "sha256:" + hashlib.sha256(b"pin-confirmation").hexdigest()
T0 = datetime(2026, 11, 20, 9, 0, 0, tzinfo=UTC)


def _load_action_helpers() -> ModuleType:
    spec = importlib.util.spec_from_file_location("core_action_helpers", _HELPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ah = _load_action_helpers()


def _relaxed(version: str = "hostile-1") -> ReviewPolicy:
    return ReviewPolicy(
        approver_permission=Permission.ACTION_APPROVE,
        self_approval_forbidden=False,
        policy_version=version,
    )


def _hostile_default() -> LoadableReviewPolicyRegistry:
    """A stored maker_checker default that allows self-approval (load bypasses validation)."""
    defaults = default_policies()
    defaults["maker_checker"] = _relaxed()
    registry = LoadableReviewPolicyRegistry()
    registry.load(StoredPolicies(kind_defaults=defaults, action_overrides={}))
    return registry


def _hostile_overrides() -> LoadableReviewPolicyRegistry:
    """Stored per-kind maker_checker overrides allowing self-approval, pinned and not pinned."""
    overrides = {("maker_checker", kind): _relaxed() for kind in (*FIVE, UNPINNED)}
    registry = LoadableReviewPolicyRegistry()
    registry.load(StoredPolicies(kind_defaults=default_policies(), action_overrides=overrides))
    return registry


def _pin_logs(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records if r.name == _LOGGER and SELF_APPROVAL_PINNED in r.getMessage()
    ]


# -- the pinned set --------------------------------------------------------------------------


def test_pinned_set_is_the_platform_control_kinds() -> None:
    # PRP-121 pins lineage_push as well (its clarification 7).
    # PRP-133 pins ticket_create (an external record needs a second person).
    extra = {"lineage_push", "ticket_create"}
    assert frozenset(FIVE) | extra == PINNED_NO_SELF_APPROVAL
    assert PINNED_NO_SELF_APPROVAL - extra == PLATFORM_CONTROL_ACTION_KINDS
    assert SELF_APPROVAL_PINNED == "self_approval_pinned"


# -- resolve ---------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", FIVE)
def test_hostile_maker_checker_default_is_pinned_and_logged(
    kind: str, caplog: pytest.LogCaptureFixture
) -> None:
    registry = _hostile_default()
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        policy = registry.resolve("maker_checker", kind)
    assert policy.self_approval_forbidden is True
    # Only the flag is pinned: approver rule, timers and version stay the stored policy.
    stored = _relaxed()
    assert policy.model_dump(exclude={"self_approval_forbidden"}) == stored.model_dump(
        exclude={"self_approval_forbidden"}
    )
    assert policy.approver_permission is Permission.ACTION_APPROVE
    logs = _pin_logs(caplog)
    assert len(logs) == 1
    message = logs[0].getMessage()
    assert kind in message and "maker_checker" in message
    assert "hostile-1" not in message  # no policy body in the log


@pytest.mark.parametrize("kind", FIVE)
def test_hostile_per_kind_override_is_pinned_and_logged(
    kind: str, caplog: pytest.LogCaptureFixture
) -> None:
    registry = _hostile_overrides()
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert registry.resolve("maker_checker", kind).self_approval_forbidden is True
    assert len(_pin_logs(caplog)) == 1


def test_a_pinned_kind_is_logged_once_however_often_it_is_resolved(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = _hostile_overrides()
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        for _ in range(5):
            for kind in FIVE:
                assert registry.resolve("maker_checker", kind).self_approval_forbidden is True
    assert len(_pin_logs(caplog)) == len(FIVE)


def test_every_other_kind_is_pinned_too(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _hostile_overrides().resolve("maker_checker", UNPINNED).self_approval_forbidden
        assert _hostile_default().resolve("maker_checker", UNPINNED).self_approval_forbidden
        assert _hostile_default().resolve("maker_checker").self_approval_forbidden
    assert len(_pin_logs(caplog)) == 3


@pytest.mark.parametrize("kind", FIVE)
def test_defaults_are_untouched_and_silent(kind: str, caplog: pytest.LogCaptureFixture) -> None:
    registry = LoadableReviewPolicyRegistry()
    registry.load(None)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        policy = registry.resolve("maker_checker", kind)
    assert policy == default_policies()["maker_checker"]
    assert _pin_logs(caplog) == []


def _document(overrides: list[dict[str, Any]]) -> ReviewPolicyDocument:
    def settings(**over: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "self_approval_forbidden": True,
            "approver_permission": "action.approve",
            "assignment_timeout_seconds": 14400,
            "sla_seconds": 3600,
            "escalation_step_seconds": 7200,
            "max_escalations": 3,
            "expiry_seconds": 259200,
        }
        base.update(over)
        return base

    return ReviewPolicyDocument.model_validate(
        {
            "schema_version": "1.0.0",
            "policy_version": "stored-pin-1",
            "kind_defaults": [
                {"review_kind": "maker_checker", "policy": settings()},
                {
                    "review_kind": "relationship",
                    "policy": settings(approver_permission="catalog.curate"),
                },
            ],
            "action_overrides": [
                {
                    "review_kind": o["review_kind"],
                    "action_kind": o["action_kind"],
                    "policy": {
                        **settings(approver_permission="catalog.curate"),
                        "self_approval_forbidden": False,
                    },
                }
                for o in overrides
            ],
        }
    )


async def test_stored_document_override_for_a_pinned_kind_is_pinned(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A stored document the validator accepts (a non-maker_checker review kind) still pins."""
    document = _document(
        [
            {"review_kind": "relationship", "action_kind": "capture_policy_change"},
            {"review_kind": "relationship", "action_kind": UNPINNED},
        ]
    )
    registry = LoadableReviewPolicyRegistry()
    registry.load(policies_from_document(document))
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        pinned = registry.resolve("relationship", "capture_policy_change")
        other = registry.resolve("relationship", UNPINNED)
    assert pinned.self_approval_forbidden is True
    assert pinned.approver_permission is Permission.CATALOG_CURATE  # only the flag changes
    assert other.self_approval_forbidden is True
    assert len(_pin_logs(caplog)) == 2


def test_stored_maker_checker_loosening_is_still_refused_by_validation() -> None:
    """The validator keeps refusing maker_checker loosening; the pin is defense in depth."""
    document = _document([{"review_kind": "maker_checker", "action_kind": "agent_version_approve"}])
    with pytest.raises(InvalidSchemaError) as caught:
        policies_from_document(document)
    assert caught.value.reason == "maker_checker_loosened"


# -- end to end: the HITL decision refuses the maker --------------------------------------------


class _Authorizer:
    async def can_review(
        self, principal_id: str, customer_id: str, domain_id: str, permission: Permission
    ) -> bool:
        return domain_id == DOMAIN and permission is Permission.ACTION_APPROVE


def _actor(pseudonym: str) -> Actor:
    return Actor.model_validate(
        {"principal_pseudonym": pseudonym, "principal_kind": "user", "on_behalf_of": None}
    )


MAKER = _actor("p-pinmaker")
CHECKER = _actor("p-pinchecker")


def _hitl(registry: LoadableReviewPolicyRegistry) -> HitlService:
    audit = AuditRepository(InMemoryAuditStore())
    return HitlService(
        InMemoryHitlStore(),
        DecisionLog(audit, InMemoryDecisionStore()),
        audit,
        registry,
        _Authorizer(),
    )


async def _open(service: HitlService, action_kind: str) -> str:
    item = await service.open_item(
        kind="maker_checker",
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        subject_ref=TARGET,
        now=T0,
        correlation_id="corr-pin-open-0001",
        action_kind=action_kind,
        intent_id=str(uuid.uuid4()),
        confirmation_hash=CONFIRMATION,
        maker_principal_id=MAKER_ID,
        maker=MAKER,
        opened_by=MAKER,
        scope_hash=SCOPE,
        channel="rest",
    )
    return item.item_id


async def _decide(service: HitlService, item_id: str, principal_id: str, reviewer: Actor) -> Any:
    return await service.decide(
        item_id,
        principal_id,
        reviewer,
        "approved",
        "reviewed",
        CONFIRMATION,
        T0 + timedelta(minutes=1),
        "corr-pin-decide-0001",
        scope_hash=SCOPE,
    )


@pytest.mark.parametrize("hostile", [_hostile_default, _hostile_overrides])
@pytest.mark.parametrize("kind", FIVE)
async def test_maker_is_refused_through_the_hitl_decision(kind: str, hostile: Any) -> None:
    service = _hitl(hostile())
    item_id = await _open(service, kind)
    with pytest.raises(ForbiddenError) as caught:
        await _decide(service, item_id, MAKER_ID, MAKER)
    assert caught.value.reason == "self_approval_forbidden"
    decision = await _decide(service, item_id, CHECKER_ID, CHECKER)
    assert decision.self_approval_allowed is False


async def test_any_action_kind_refuses_the_maker() -> None:
    service = _hitl(_hostile_overrides())
    item_id = await _open(service, UNPINNED)
    with pytest.raises(ForbiddenError) as caught:
        await _decide(service, item_id, MAKER_ID, MAKER)
    assert caught.value.reason == "self_approval_forbidden"


# -- end to end: the action service re-enforces it with the resolved policy ---------------------


def _draft(kind: str) -> DraftRequest:
    return DraftRequest.model_validate(
        {
            "action_kind": kind,
            "target": {"canonical_id": ah.TARGET_ID, "entity_type": "agent_version"},
            "target_version": ah.TARGET_VERSION,
            "proposed_diff": {
                "format": "json_patch",
                "operations": [{"op": "replace", "path": "/approval/state", "value": "approved"}],
            },
            "evidence": [],
            "idempotency_key": f"pin-test-{kind}",
            "channel": "rest",
            "dry_run": False,
        }
    )


async def _apply_as_maker(kind: str, registry: LoadableReviewPolicyRegistry) -> Any:
    harness = ah.Harness()
    stored = await harness.awaiting_approval(_draft(kind))
    bound = stored.intent.confirmation_hash
    assert bound is not None
    return harness, await harness.service.apply_approval(
        stored.key,
        ah.MAKER,
        approved=True,
        approved_confirmation_hash=bound.root,
        current_target_version=ah.TARGET_VERSION,
        self_approval_forbidden=registry.resolve("maker_checker", kind).self_approval_forbidden,
    )


@pytest.mark.parametrize("kind", FIVE)
async def test_action_service_refuses_the_maker_under_a_hostile_policy(kind: str) -> None:
    with pytest.raises(ForbiddenError) as caught:
        await _apply_as_maker(kind, _hostile_overrides())
    assert caught.value.reason == SELF_APPROVAL_PROHIBITED


async def test_action_service_refuses_the_maker_for_any_action_kind() -> None:
    with pytest.raises(ForbiddenError) as caught:
        await _apply_as_maker(UNPINNED, _hostile_overrides())
    assert caught.value.reason == SELF_APPROVAL_PROHIBITED
