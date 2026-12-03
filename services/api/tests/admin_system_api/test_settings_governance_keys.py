"""PRP-109 item 1b: the PRP-99 ``interaction_capture`` and ``notifications`` keys through the route.

A PUT must store exactly the document the readers load: capture through the stored-settings
snapshot (``system.interaction_capture``), notifications through ``ChannelRegistry`` (the bare
``notifications`` id). The capture cases are strict xfails while core's ``_SETTING_MEMBERS`` does
not list ``interaction_capture`` (a file outside the item's ownership) and run normally after.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from neurosphere_api.admin.system.settings_router import ABSENT_ETAG
from neurosphere_core.admin.runtime import (
    SYSTEM_SETTING_KIND,
    load_stored_settings,
)
from neurosphere_core.interactions.policy import capture_setting_enabled
from neurosphere_core.notifications.registry import ChannelRegistry
from system_harness import (  # pyright: ignore[reportMissingImports]
    MI,
    SystemWorld,
    configure_env,
)

CUSTOMER = "contoso"
_STORAGE = (
    "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ns"
    "/providers/Microsoft.Storage/storageAccounts/stnscontoso"
)


def capture_body(enabled: bool = True) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "setting_key": "interaction_capture",
        "enabled": enabled,
        "interaction_capture": {
            "kek_provider": "key_vault_key",
            "kek_uri": "https://kv-ns-contoso.vault.azure.net/keys/interaction-kek",
            "content_storage_account_resource_id": _STORAGE,
            "content_container": "interaction-content",
            "credential": MI,
            "max_content_chars_per_interaction": 65536,
            "shed_capture_at_queue_percent": 80,
        },
    }


def _core_accepts_capture() -> bool:
    from neurosphere_core.admin import validate_admin_body
    from neurosphere_core.errors import InvalidSchemaError

    try:
        validate_admin_body("system_setting", capture_body(), customer_id=CUSTOMER, cloud=None)
    except InvalidSchemaError:
        return False
    return True


CAPTURE_XFAIL = pytest.mark.xfail(
    not _core_accepts_capture(),
    strict=True,
    reason="core _SETTING_MEMBERS does not list interaction_capture yet (PRP-109 item 1b)",
)


def notifications_body(host: str = "contoso.webhook.office.com") -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "setting_key": "notifications",
        "enabled": True,
        "notifications": {"egress_allowed_hosts": [host], "max_attempts": 8},
    }


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)


def test_notifications_put_is_what_the_registry_reads() -> None:
    world = SystemWorld.build()
    registry = ChannelRegistry(world.repository)
    assert asyncio.run(registry.settings(CUSTOMER)) is None

    created = world.put("notifications", notifications_body(), ABSENT_ETAG)
    assert created.status_code == 200, created.text
    assert created.json()["document_id"] == "notifications"

    setting = asyncio.run(registry.settings(CUSTOMER))
    assert setting is not None
    assert [h.root for h in setting.egress_allowed_hosts] == ["contoso.webhook.office.com"]
    stored = asyncio.run(world.repository.get(CUSTOMER, SYSTEM_SETTING_KIND, "notifications"))
    assert stored is not None and stored.body.setting_key == "notifications"  # type: ignore[union-attr]

    view = world.get("/settings/notifications").json()
    assert view["source"] == "default" and view["entries"][0]["document_id"] == "notifications"
    # Replace needs the ETag, and a stale create is refused like every other key.
    again = world.put("notifications", notifications_body("hooks.example.test"), ABSENT_ETAG)
    assert again.status_code == 409
    replaced = world.put(
        "notifications", notifications_body("hooks.example.test"), created.headers["etag"]
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["diff"][0]["after"] == "hooks.example.test"
    # Audit records exist and carry no host values.
    assert [r["kind"] for r in world.records()][:2] == ["before", "after"]
    assert "hooks.example.test" not in str(world.records())


def test_notifications_member_mismatch_is_refused_and_nothing_stored() -> None:
    world = SystemWorld.build()
    response = world.put("notifications", capture_body(), ABSENT_ETAG)
    assert response.status_code == 422
    assert response.json()["reason"] == "setting_key_mismatch"
    assert asyncio.run(ChannelRegistry(world.repository).settings(CUSTOMER)) is None


@CAPTURE_XFAIL
def test_capture_put_is_what_the_interactions_builder_reads() -> None:
    world = SystemWorld.build()
    created = world.put("interaction_capture", capture_body(), ABSENT_ETAG)
    assert created.status_code == 200, created.text
    assert created.json()["document_id"] == "system.interaction_capture"

    snapshot = asyncio.run(load_stored_settings(world.repository, CUSTOMER, cloud="commercial"))
    assert snapshot.status == "loaded" and "interaction_capture" not in snapshot.invalid
    assert capture_setting_enabled(snapshot.setting("interaction_capture")) is True

    disabled = world.put(
        "interaction_capture", capture_body(enabled=False), created.headers["etag"]
    )
    assert disabled.status_code == 200, disabled.text
    snapshot = asyncio.run(load_stored_settings(world.repository, CUSTOMER, cloud="commercial"))
    assert capture_setting_enabled(snapshot.setting("interaction_capture")) is False


def test_new_keys_are_listed_with_default_source_even_when_env_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_NOTIFICATIONS_ANYTHING", "x")
    world = SystemWorld.build()
    items = {i["key"]: i for i in world.get("/settings").json()["items"]}
    for key in ("interaction_capture", "notifications"):
        assert items[key]["source"] == "default"
        assert items[key]["etag"] == ABSENT_ETAG
        assert items[key]["applied_by_runtime"] is True


def test_permission_matches_the_existing_keys() -> None:
    from system_harness import ANALYST  # pyright: ignore[reportMissingImports]

    world = SystemWorld.build()
    assert (
        world.put("notifications", notifications_body(), ABSENT_ETAG, who=ANALYST).status_code
        == 403
    )
