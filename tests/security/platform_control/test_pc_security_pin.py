"""Hostile persisted defaults and overrides cannot self-approve governed changes."""

import logging

import pytest
from neurosphere_core.errors import ForbiddenError

from .pc_security_support import load_helper, worker

pin = load_helper(
    "prp108_security_pin_support",
    "packages/core/tests/platform_control/test_self_approval_pin.py",
)


@pytest.mark.parametrize("kind", worker.KINDS)
@pytest.mark.parametrize("hostile", [pin._hostile_default, pin._hostile_overrides])
async def test_real_hitl_maker_denied_under_hostile_stored_policy(kind, hostile, caplog):
    registry = hostile()
    service = pin._hitl(registry)
    with caplog.at_level(logging.WARNING, logger=pin._LOGGER):
        item_id = await pin._open(service, kind)
        with pytest.raises(ForbiddenError) as caught:
            await pin._decide(service, item_id, pin.MAKER_ID, pin.MAKER)
    assert caught.value.reason == "self_approval_forbidden"
    assert any("self_approval_pinned" in record.getMessage() for record in caplog.records)
    decision = await pin._decide(service, item_id, pin.CHECKER_ID, pin.CHECKER)
    assert decision.self_approval_allowed is False
