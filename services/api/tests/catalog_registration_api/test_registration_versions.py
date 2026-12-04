"""PRP-76 item 2: revisions written by the catalog service and read by the versions routes."""

from __future__ import annotations

import asyncio
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CAROL,
    FINANCE,
    OPERATIONS,
)
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    STEWARD_BOTH,
    STEWARD_FINANCE,
    VIEWER,
    agent_doc,
    agent_id,
    owner_doc,
    owner_id,
)
from neurosphere_core.catalog.revisions.record import plain
from registration_support import (  # pyright: ignore[reportMissingImports]
    VERSIONS,
    Registered,
    make_registered_api,
)


def _etag(reg: Registered, entity_id: str) -> str:
    stored = reg.api.stored(entity_id)
    assert stored is not None
    return stored.etag.root


def _get(reg: Registered, who: str | None, params: dict[str, Any], path: str = "") -> Any:
    headers = reg.api.h.auth(who) if who else {}
    return reg.api.h.client.get(f"{VERSIONS}{path}", params=params, headers=headers)


def _create_and_update(reg: Registered, name: str = "bot") -> str:
    created = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc(name, FINANCE, tags=["a"]))
    assert created.status_code == 201, created.text
    entity_id = agent_id(name)
    updated = reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{entity_id}",
        agent_doc(name, FINANCE, tags=["a", "b"], capabilities=["search"]),
        _etag(reg, entity_id),
    )
    assert updated.status_code == 200, updated.text
    return entity_id


def test_create_and_update_write_revisions_newest_first() -> None:
    reg = make_registered_api()
    entity_id = _create_and_update(reg)
    listed = _get(reg, VIEWER, {"entity_id": entity_id})
    assert listed.status_code == 200, listed.text
    body = listed.json()
    versions = [i["revision"]["entity_version"] for i in body["items"]]
    assert versions == [2, 1]
    assert [i["revision"]["operation"] for i in body["items"]] == ["update", "create"]
    assert all(i["reconstructed"] is False for i in body["items"])
    assert body["gaps"] == []
    newest = body["items"][0]["revision"]
    assert newest["previous_version"] == 1
    assert newest["recorded_by"] is None or ":person:" in newest["recorded_by"]
    assert "tags" in newest["changed_fields"]
    # The snapshot is the entity actually written, not the request body.
    assert newest["body"]["id"] == entity_id
    assert newest["body"]["customer_id"] == "contoso"


def test_revision_snapshot_keeps_server_owned_fields_after_immutable_merge() -> None:
    reg = make_registered_api()
    created = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("snap", FINANCE))
    entity_id = agent_id("snap")
    hostile = agent_doc("snap", FINANCE, customer_id="evil", cloud="government")
    reg.api.put(STEWARD_FINANCE, f"/entities/{entity_id}", hostile, _etag(reg, entity_id))
    assert created.status_code == 201
    listed = _get(reg, STEWARD_FINANCE, {"entity_id": entity_id}).json()
    newest = listed["items"][0]["revision"]
    assert newest["body"]["customer_id"] == "contoso"
    assert newest["body"]["cloud"] == "commercial"


def test_deprecate_and_recertify_write_revisions() -> None:
    reg = make_registered_api()
    reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("old", FINANCE))
    agent = agent_id("old")
    done = reg.api.post(
        STEWARD_FINANCE,
        f"/entities/{agent}/deprecate",
        None,
        headers={"If-Match": _etag(reg, agent)},
    )
    assert done.status_code == 200, done.text
    reg.api.post(STEWARD_FINANCE, "/entities", owner_doc("o1", FINANCE))
    owner = owner_id("o1")
    recert = reg.api.post(
        STEWARD_FINANCE,
        f"/entities/{owner}/recertify",
        {"valid_for_days": 30},
        headers={"If-Match": _etag(reg, owner)},
    )
    assert recert.status_code == 200, recert.text
    old_ops = [
        i["revision"]["operation"]
        for i in _get(reg, STEWARD_FINANCE, {"entity_id": agent}).json()["items"]
    ]
    owner_ops = [
        i["revision"]["operation"]
        for i in _get(reg, STEWARD_FINANCE, {"entity_id": owner}).json()["items"]
    ]
    assert old_ops == ["deprecate", "create"]
    assert owner_ops == ["recertify", "create"]


def test_import_writes_import_revisions() -> None:
    reg = make_registered_api()
    result = reg.api.post(
        STEWARD_FINANCE, "/import", {"items": [agent_doc("imp", FINANCE)], "dry_run": False}
    )
    assert result.status_code == 200, result.text
    listed = _get(reg, STEWARD_FINANCE, {"entity_id": agent_id("imp")}).json()
    assert [i["revision"]["operation"] for i in listed["items"]] == ["import"]


def test_failed_entity_write_leaves_no_revision() -> None:
    reg = make_registered_api()
    reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("dup", FINANCE))
    duplicate = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("dup", FINANCE))
    assert duplicate.status_code == 422
    stale = reg.api.put(
        STEWARD_FINANCE, f"/entities/{agent_id('dup')}", agent_doc("dup", FINANCE), '"wrong"'
    )
    assert stale.status_code >= 400
    listed = _get(reg, STEWARD_FINANCE, {"entity_id": agent_id("dup")}).json()
    assert [i["revision"]["entity_version"] for i in listed["items"]] == [1]


def test_legacy_entity_answers_one_reconstructed_revision() -> None:
    reg = make_registered_api()
    reg.api.seed(agent_doc("legacy", FINANCE))
    response = _get(reg, VIEWER, {"entity_id": agent_id("legacy")})
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 1
    only = body["items"][0]
    assert only["reconstructed"] is True
    assert only["revision"]["previous_version"] is None
    assert only["revision"]["body"]["id"] == agent_id("legacy")
    assert body["gaps"] == []
    # Never stored, so nothing was invented.
    assert reg.store is not None
    scope = asyncio.run(reg.api.scope_of(STEWARD_FINANCE))
    assert asyncio.run(reg.store.list(scope, agent_id("legacy"))).items == ()


def test_legacy_entity_updated_later_has_real_history_without_invented_versions() -> None:
    reg = make_registered_api()
    reg.api.seed(agent_doc("later", FINANCE))
    entity_id = agent_id("later")
    reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{entity_id}",
        agent_doc("later", FINANCE, tags=["x"]),
        _etag(reg, entity_id),
    )
    body = _get(reg, STEWARD_FINANCE, {"entity_id": entity_id}).json()
    assert [i["revision"]["entity_version"] for i in body["items"]] == [2]
    assert body["items"][0]["reconstructed"] is False
    assert body["gaps"] == []  # versions before the first stored revision are not gaps


def test_gap_is_marked_after_the_newest_stored_revision() -> None:
    reg = make_registered_api()
    entity_id = _create_and_update(reg, "gappy")
    assert reg.store is not None
    rows = reg.store._rows
    # A revision older than the oldest stored one is the history start, not a gap.
    del rows[next(k for k in rows if k[3] == 1)]
    body = _get(reg, STEWARD_FINANCE, {"entity_id": entity_id}).json()
    assert [i["revision"]["entity_version"] for i in body["items"]] == [2]
    assert body["gaps"] == []
    # Version 3 was written but its revision is missing: newer than the newest stored one.
    reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{entity_id}",
        agent_doc("gappy", FINANCE, tags=["z"]),
        _etag(reg, entity_id),
    )
    del rows[next(k for k in rows if k[3] == 3)]
    body = _get(reg, STEWARD_FINANCE, {"entity_id": entity_id}).json()
    assert [i["revision"]["entity_version"] for i in body["items"]] == [2]
    assert body["gaps"] == [3]


def test_gap_between_two_stored_revisions() -> None:
    reg = make_registered_api()
    entity_id = _create_and_update(reg, "mid")
    assert reg.store is not None
    reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{entity_id}",
        agent_doc("mid", FINANCE, tags=["q"]),
        _etag(reg, entity_id),
    )
    rows = reg.store._rows
    del rows[next(k for k in rows if k[3] == 2)]
    body = _get(reg, STEWARD_FINANCE, {"entity_id": entity_id}).json()
    assert [i["revision"]["entity_version"] for i in body["items"]] == [3, 1]
    assert body["gaps"] == [2]


def test_paging_is_bounded_and_cursor_continues() -> None:
    reg = make_registered_api()
    entity_id = _create_and_update(reg, "paged")
    first = _get(reg, VIEWER, {"entity_id": entity_id, "limit": 1}).json()
    assert [i["revision"]["entity_version"] for i in first["items"]] == [2]
    assert first["next_cursor"]
    second = _get(reg, VIEWER, {"entity_id": entity_id, "limit": 1, "cursor": first["next_cursor"]})
    assert [i["revision"]["entity_version"] for i in second.json()["items"]] == [1]
    assert second.json()["next_cursor"] is None
    assert _get(reg, VIEWER, {"entity_id": entity_id, "limit": 101}).status_code == 422
    bad = _get(reg, VIEWER, {"entity_id": entity_id, "cursor": "not-a-cursor"})
    assert bad.status_code == 422
    assert bad.json()["reason"] == "invalid_cursor"


def test_out_of_scope_and_missing_entities_answer_the_same_404() -> None:
    reg = make_registered_api()
    reg.api.post(STEWARD_BOTH, "/entities", agent_doc("ops-bot", OPERATIONS))
    outside = _get(reg, VIEWER, {"entity_id": agent_id("ops-bot")})
    missing = _get(reg, VIEWER, {"entity_id": agent_id("does-not-exist")})
    assert outside.status_code == missing.status_code == 404
    assert outside.json() == missing.json() or (
        outside.json()["reason"] == missing.json()["reason"] == "entity_not_found"
    )
    diff = _get(reg, VIEWER, {"entity_id": agent_id("ops-bot"), "from": 1, "to": 2}, "/diff")
    assert diff.status_code == 404


def test_permission_is_required() -> None:
    reg = make_registered_api()
    reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("p", FINANCE))
    assert _get(reg, None, {"entity_id": agent_id("p")}).status_code == 401
    assert _get(reg, CAROL, {"entity_id": agent_id("p")}).status_code in (403, 404)


def test_unconfigured_store_answers_503() -> None:
    reg = make_registered_api(store=None)
    created = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("none", FINANCE))
    assert created.status_code == 201  # no store: writes are unchanged
    assert "X-NeuroSphere-Warning" not in created.headers
    for path, params in (
        ("", {"entity_id": agent_id("none")}),
        ("/diff", {"entity_id": agent_id("none"), "from": 1, "to": 2}),
    ):
        response = _get(reg, STEWARD_FINANCE, params, path)
        assert response.status_code == 503
        assert response.json()["reason"] == "revisions_unconfigured"


def test_diff_reports_field_capability_and_tag_changes() -> None:
    reg = make_registered_api()
    entity_id = _create_and_update(reg, "diffy")
    response = _get(reg, VIEWER, {"entity_id": entity_id, "from": 1, "to": 2}, "/diff")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["from_version"] == 1
    assert body["to_version"] == 2
    assert body["tag_changes"]["added"] == ["b"]
    assert body["capability_changes"]["added"] == ["search"]
    paths = {c["path"] for c in body["changes"]}
    assert "/etag" not in paths
    assert "/updated_at" not in paths


def test_diff_range_and_missing_revisions() -> None:
    reg = make_registered_api()
    entity_id = _create_and_update(reg, "range")
    same = _get(reg, VIEWER, {"entity_id": entity_id, "from": 2, "to": 2}, "/diff")
    assert same.status_code == 422
    assert same.json()["reason"] == "revision_range_invalid"
    backwards = _get(reg, VIEWER, {"entity_id": entity_id, "from": 2, "to": 1}, "/diff")
    assert backwards.status_code == 422
    absent = _get(reg, VIEWER, {"entity_id": entity_id, "from": 1, "to": 9}, "/diff")
    assert absent.status_code == 404
    assert absent.json()["reason"] == "revision_not_found"


def test_recorded_revision_matches_the_stored_entity() -> None:
    reg = make_registered_api()
    entity_id = _create_and_update(reg, "match")
    stored = reg.api.stored(entity_id)
    assert stored is not None
    assert reg.store is not None
    scope = asyncio.run(reg.api.scope_of(STEWARD_FINANCE))
    revision = asyncio.run(reg.store.get(scope, entity_id, int(plain(stored.version))))
    assert revision is not None
    assert plain(revision.body.etag) == stored.etag.root
