"""diff_revisions: deterministic, nested paths, server-owned fields ignored, capped."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision
from neurosphere_core.catalog.revisions import diff, diff_revisions
from neurosphere_core.errors import InvalidSchemaError

from .revisions_testkit import AGENT_ID, agent, revision


def _pair(**newer: Any) -> tuple[EntityRevision, EntityRevision]:
    older = revision(1)
    return older, revision(2, previous=agent(1), **newer)


def test_identical_content_has_no_changes_and_ignores_server_owned_fields() -> None:
    older, newer = _pair()  # version, etag and updated_at differ; nothing else does
    result = diff_revisions(older, newer)
    assert result.changes == []
    assert result.truncated is False
    assert result.capability_changes.added == []
    assert result.tag_changes.removed == []
    assert (result.from_version.root, result.to_version.root) == (1, 2)


def test_scalar_changes_are_reported_by_path_and_sorted() -> None:
    older, newer = _pair(display_name="Renamed", platform="copilot-studio")
    result = diff_revisions(older, newer)
    rows = [(c.path, c.op, c.before, c.after) for c in result.changes]
    assert [r[0] for r in rows] == ["/display_name", "/platform"]
    assert rows[0] == ("/display_name", "changed", "Invoice bot", "Renamed")
    assert all(r[1] == "changed" for r in rows)


def test_nested_object_members_become_deeper_paths() -> None:
    older = revision(1, attributes={"keep": "a", "gone": "x", "edit": 1})
    newer = revision(
        2,
        previous=agent(1, attributes={"keep": "a", "gone": "x", "edit": 1}),
        attributes={"keep": "a", "edit": 2, "fresh": True},
    )
    result = diff_revisions(older, newer)
    got = {c.path: (c.op, c.before, c.after) for c in result.changes}
    assert got == {
        "/attributes/edit": ("changed", 1.0, 2.0),
        "/attributes/fresh": ("added", None, True),
        "/attributes/gone": ("removed", "x", None),
    }


def test_capability_and_tag_changes_are_sorted_set_differences() -> None:
    older = revision(1, capabilities=["b.read", "a.write"], tags=["x", "y"])
    newer = revision(
        2,
        previous=agent(1, capabilities=["b.read", "a.write"], tags=["x", "y"]),
        capabilities=["b.read", "z.run", "c.exec"],
        tags=["y", "w"],
    )
    result = diff_revisions(older, newer)
    assert [c.root for c in result.capability_changes.added] == ["c.exec", "z.run"]
    assert [c.root for c in result.capability_changes.removed] == ["a.write"]
    assert [t.root for t in result.tag_changes.added] == ["w"]
    assert [t.root for t in result.tag_changes.removed] == ["x"]


def test_output_is_deterministic() -> None:
    older, newer = _pair(display_name="Renamed", tags=["b", "a"], capabilities=["q.z", "q.a"])
    first = diff_revisions(older, newer).model_dump_json()
    second = diff_revisions(older, newer).model_dump_json()
    assert first == second


def test_changes_are_capped_with_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(diff, "MAX_DIFF_CHANGES", 1)
    older, newer = _pair(display_name="Renamed", platform="other")
    result = diff_revisions(older, newer)
    assert [c.path for c in result.changes] == ["/display_name"]
    assert result.truncated is True


def test_exactly_at_the_cap_is_not_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(diff, "MAX_DIFF_CHANGES", 2)
    older, newer = _pair(display_name="Renamed", platform="other")
    assert diff_revisions(older, newer).truncated is False


def test_the_cap_matches_the_contract() -> None:
    assert diff.MAX_DIFF_CHANGES == 200


def test_a_bad_pair_is_refused() -> None:
    one, two = revision(1), revision(2, previous=agent(1))
    for left, right in ((two, one), (one, one)):
        with pytest.raises(InvalidSchemaError) as caught:
            diff_revisions(left, right)
        assert caught.value.reason == "revision_range_invalid"
    other_id = f"{AGENT_ID}-2"
    foreign = revision(2, previous=agent(1), id=other_id)
    with pytest.raises(InvalidSchemaError):
        diff_revisions(one, foreign)
