"""PRP-76 item 2: a bad ``semver`` on an AgentVersion is 422 ``invalid_version_label`` on create
and update; the free-text ``version_label`` is never validated."""

from __future__ import annotations

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    STEWARD_FINANCE,
    agent_doc,
)
from registration_support import (  # pyright: ignore[reportMissingImports]
    agent_version_doc,
    agent_version_id,
    make_registered_api,
)

BAD = ["1.2", "v1.2.3", "01.2.3", "1.2.3.4", "latest", "", " 1.0.0", 5, ["1.0.0"]]


@pytest.mark.parametrize("value", BAD)
def test_create_refuses_a_bad_semver(value: object) -> None:
    reg = make_registered_api()
    response = reg.api.post(STEWARD_FINANCE, "/entities", agent_version_doc("bad", semver=value))
    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "invalid_version_label"
    assert reg.api.stored(agent_version_id("bad")) is None


@pytest.mark.parametrize("value", ["1.2.3", "0.0.1", "1.0.0-rc.1", "2.1.0+build.5", None])
def test_create_accepts_semver_or_null(value: object) -> None:
    reg = make_registered_api()
    response = reg.api.post(STEWARD_FINANCE, "/entities", agent_version_doc("good", semver=value))
    assert response.status_code == 201, response.text


@pytest.mark.parametrize("value", BAD)
def test_update_refuses_a_bad_semver(value: object) -> None:
    reg = make_registered_api()
    reg.api.post(STEWARD_FINANCE, "/entities", agent_version_doc("upd", semver="1.0.0"))
    stored = reg.api.stored(agent_version_id("upd"))
    assert stored is not None
    response = reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{agent_version_id('upd')}",
        agent_version_doc("upd", semver=value),
        stored.etag.root,
    )
    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "invalid_version_label"
    after = reg.api.stored(agent_version_id("upd"))
    assert after is not None
    assert after.etag.root == stored.etag.root  # nothing was written


def test_update_with_a_valid_semver_is_stored() -> None:
    reg = make_registered_api()
    reg.api.post(STEWARD_FINANCE, "/entities", agent_version_doc("ok", semver="1.0.0"))
    stored = reg.api.stored(agent_version_id("ok"))
    assert stored is not None
    response = reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{agent_version_id('ok')}",
        agent_version_doc("ok", semver="1.1.0"),
        stored.etag.root,
    )
    assert response.status_code == 200, response.text
    assert response.json()["semver"] == "1.1.0"


def test_free_text_version_label_is_not_validated() -> None:
    reg = make_registered_api()
    response = reg.api.post(
        STEWARD_FINANCE,
        "/entities",
        agent_version_doc("label", version_label="my favourite build!"),
    )
    assert response.status_code == 201, response.text


def test_semver_check_never_leaks_schema_feedback_to_an_out_of_scope_caller() -> None:
    reg = make_registered_api()
    response = reg.api.post(
        STEWARD_FINANCE, "/entities", agent_version_doc("x", OPERATIONS, semver="nope")
    )
    assert response.status_code == 403  # authorization runs before any schema feedback


def test_import_reports_a_bad_semver_per_item() -> None:
    reg = make_registered_api()
    result = reg.api.post(
        STEWARD_FINANCE,
        "/import",
        {"items": [agent_version_doc("imp", semver="1.2")], "dry_run": True},
    )
    assert result.status_code == 200, result.text
    item = result.json()["items"][0]
    assert item["status"] == "rejected"
    assert item["code"] == "invalid_version_label"


def test_other_entity_types_are_unaffected() -> None:
    reg = make_registered_api()
    response = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("plain", FINANCE))
    assert response.status_code == 201
