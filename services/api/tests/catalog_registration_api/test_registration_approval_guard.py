"""PRP-76 item 2: the registration guard (PRP-108 ``RegistrationCheck``) on the only paths that can
set an AgentVersion ``active`` directly: create and import. ``update`` never moves lifecycle."""

from __future__ import annotations

import pytest
from catalog_api_helpers import STEWARD_FINANCE  # pyright: ignore[reportMissingImports]
from registration_support import (  # pyright: ignore[reportMissingImports]
    FakeDecider,
    agent_version_doc,
    agent_version_id,
    install_plane,
    make_registered_api,
)

CHAIN = "contoso.finance"


def test_enforce_refuses_an_active_agent_version_and_writes_nothing() -> None:
    reg = make_registered_api()
    decider = FakeDecider("enforce")
    install_plane(reg.api, decider)
    response = reg.api.post(
        STEWARD_FINANCE, "/entities", agent_version_doc("act", lifecycle_status="active")
    )
    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "registration_blocked"
    assert decider.calls == 1
    assert reg.api.stored(agent_version_id("act")) is None
    assert reg.store is not None and not reg.store._rows


def test_enforce_refusal_is_recorded_as_a_denial() -> None:
    import asyncio

    reg = make_registered_api()
    install_plane(reg.api, FakeDecider("enforce"))
    reg.api.post(STEWARD_FINANCE, "/entities", agent_version_doc("den", lifecycle_status="active"))
    records = asyncio.run(reg.api.audit_records(CHAIN))
    text = " ".join(str(r.model_dump(mode="json")) for r in records)
    assert "registration_blocked" in text


def test_enforce_still_allows_a_draft_agent_version() -> None:
    reg = make_registered_api()
    decider = FakeDecider("enforce")
    install_plane(reg.api, decider)
    response = reg.api.post(STEWARD_FINANCE, "/entities", agent_version_doc("draft"))
    assert response.status_code == 201, response.text
    assert decider.calls == 0  # only an AgentVersion born active is checked


@pytest.mark.parametrize("mode", ["audit", "off"])
def test_audit_and_off_leave_behaviour_unchanged(mode: str) -> None:
    reg = make_registered_api()
    decider = FakeDecider(mode)
    install_plane(reg.api, decider)
    response = reg.api.post(
        STEWARD_FINANCE, "/entities", agent_version_doc(f"a-{mode}", lifecycle_status="active")
    )
    assert response.status_code == 201, response.text
    assert response.json()["lifecycle_status"] == "active"
    assert decider.calls == 1


def test_no_governance_plane_leaves_behaviour_unchanged() -> None:
    reg = make_registered_api()
    response = reg.api.post(
        STEWARD_FINANCE, "/entities", agent_version_doc("noplane", lifecycle_status="active")
    )
    assert response.status_code == 201, response.text


def test_import_is_refused_per_item_under_enforce() -> None:
    reg = make_registered_api()
    install_plane(reg.api, FakeDecider("enforce"))
    result = reg.api.post(
        STEWARD_FINANCE,
        "/import",
        {
            "items": [
                agent_version_doc("imp-active", lifecycle_status="active"),
                agent_version_doc("imp-draft"),
            ],
            "dry_run": False,
        },
    )
    assert result.status_code == 422, result.text
    items = {i["id"]: i for i in result.json()["items"]}
    assert items[agent_version_id("imp-active")]["status"] == "rejected"
    assert items[agent_version_id("imp-active")]["code"] == "registration_blocked"
    assert reg.api.stored(agent_version_id("imp-active")) is None
    assert reg.api.stored(agent_version_id("imp-draft")) is None  # all-or-report


def test_import_is_allowed_in_audit_mode() -> None:
    reg = make_registered_api()
    install_plane(reg.api, FakeDecider("audit"))
    result = reg.api.post(
        STEWARD_FINANCE,
        "/import",
        {"items": [agent_version_doc("imp-ok", lifecycle_status="active")], "dry_run": False},
    )
    assert result.status_code == 200, result.text
    assert reg.api.stored(agent_version_id("imp-ok")) is not None


def test_update_cannot_activate_an_agent_version_in_any_mode() -> None:
    reg = make_registered_api()
    reg.api.post(STEWARD_FINANCE, "/entities", agent_version_doc("stay-draft"))
    for mode in ("enforce", "audit", "off"):
        install_plane(reg.api, FakeDecider(mode))
        stored = reg.api.stored(agent_version_id("stay-draft"))
        assert stored is not None
        response = reg.api.put(
            STEWARD_FINANCE,
            f"/entities/{agent_version_id('stay-draft')}",
            agent_version_doc("stay-draft", lifecycle_status="active"),
            stored.etag.root,
        )
        assert response.status_code == 200, response.text
        assert response.json()["lifecycle_status"] == "draft"
        assert response.json()["approval"] is None
