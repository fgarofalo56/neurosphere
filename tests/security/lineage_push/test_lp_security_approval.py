"""``lineage_push`` needs approval by someone other than the requester, and the confirmation binds
the exact export: a changed edge set is a different intent (PRP-121 item 7)."""

from __future__ import annotations

import pytest
from neurosphere_api.actions.service import GOVERNED_ROUTE_KINDS
from neurosphere_api.actions.settings import ActionApiSettings
from neurosphere_connector.write import WriteRequest
from neurosphere_connector_unity_catalog.lineage_push import UnityLineagePushConnector
from neurosphere_core.admin.platform.review_policy import (
    PINNED_NO_SELF_APPROVAL,
    LoadableReviewPolicyRegistry,
)
from neurosphere_core.errors import CapabilityUnavailableError, ForbiddenError

from .lp_security_support import (
    MAKER_ID,
    Plane,
    RecordingUnity,
    caller,
    draft_request,
    export,
)


def test_the_kind_requires_approval_and_is_pinned() -> None:
    assert ActionApiSettings().requires_approval("lineage_push") is True
    assert "lineage_push" in PINNED_NO_SELF_APPROVAL
    policy = LoadableReviewPolicyRegistry().resolve("maker_checker", "lineage_push")
    assert policy.self_approval_forbidden is True
    assert "lineage_push" in GOVERNED_ROUTE_KINDS


async def test_the_requester_cannot_approve() -> None:
    plane = Plane()
    key, bound, version = await plane.awaiting()
    with pytest.raises(ForbiddenError):
        await plane.service.apply_approval(
            key,
            caller(MAKER_ID, "b"),
            approved=True,
            approved_confirmation_hash=bound,
            current_target_version=version,
        )
    assert (await plane.service.get(key)).state == "awaiting_approval"


async def test_a_changed_edge_set_has_another_hash_and_version() -> None:
    plane = Plane()
    one = draft_request(export())
    two = draft_request(export(summary="main.sales.other"))
    assert one.target_version != two.target_version
    _, hash_one, _ = await plane.awaiting(one)
    _, hash_two, _ = await plane.awaiting(two)
    assert hash_one != hash_two


async def test_a_confirmed_version_does_not_apply_another_export() -> None:
    unity = RecordingUnity()
    connector = UnityLineagePushConnector(unity)
    confirmed = draft_request(export())
    other = draft_request(export(summary="main.sales.other"))
    request = WriteRequest(
        target=confirmed.target,
        target_version=confirmed.target_version,
        proposed_diff=other.proposed_diff,
    )
    with pytest.raises(CapabilityUnavailableError):
        await connector.dry_run(request)
    assert unity.writes == []
