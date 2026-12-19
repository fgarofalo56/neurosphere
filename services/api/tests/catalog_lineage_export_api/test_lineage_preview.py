"""GET .../preview (PRP-121 item 5): the export the push would write, by name, before drafting."""

from __future__ import annotations

import pytest
from lineage_export_api_support import (  # pyright: ignore[reportMissingImports]
    ALIAS,
    FINANCE,
    NOBODY,
    OPERATIONS,
    OUTSIDER,
    PREFIX,
    STEWARD,
    VIEWER,
    make_env,
)


@pytest.mark.parametrize("prefix", [PREFIX, ALIAS])
def test_a_viewer_sees_asserted_edges_and_the_planned_names(prefix: str) -> None:
    env = make_env()
    response = env.preview(VIEWER, prefix=prefix)
    assert response.status_code == 200, response.text
    body = response.json()
    refs = {(e["relation_type"], e["external_target_ref"]) for e in body["edges"]}
    assert refs == {("reads", "main.sales.orders"), ("writes", "main.sales.summary")}
    assert body["skipped"]["inferred_excluded"] == 1
    assert body["export_id"].startswith("lx-")
    kinds = [p["kind"] for p in body["planned"]]
    assert kinds == ["external_metadata", "relationship", "relationship"]
    assert "catalog.lineage_export_preview" in env.audit_text()
    assert env.intents is not None


def test_inferred_only_on_request() -> None:
    env = make_env()
    body = env.preview(VIEWER, include_inferred="true").json()
    assert "main.sales.guess" in {e["external_target_ref"] for e in body["edges"]}


def test_push_back_not_available_without_a_registered_connector() -> None:
    body = make_env().preview(VIEWER).json()
    assert body["availability"] == {
        "system": "unity_catalog",
        "available": False,
        "reason": "lineage_push_disabled",
    }


def test_available_when_the_unity_connector_is_registered() -> None:
    body = make_env(connector=True).preview(VIEWER).json()
    assert body["availability"]["available"] is True


def test_purview_is_never_available() -> None:
    body = make_env(connector=True).preview(VIEWER, target_system="purview").json()
    assert body["availability"]["available"] is False
    assert body["availability"]["reason"] == "retiring (end of support 2027-11-12)"
    assert body["planned"] == []


def test_another_domain_never_appears() -> None:
    env = make_env()
    body = env.preview(VIEWER).json()
    assert "main.ops.secret_table" not in str(body)
    denied = env.preview(VIEWER, domain=OPERATIONS)
    assert denied.status_code == 403
    assert "main.ops.secret_table" not in denied.text


@pytest.mark.parametrize("who", [NOBODY, OUTSIDER, None])
def test_no_role_wrong_domain_and_anonymous_are_refused(who: str | None) -> None:
    response = make_env().preview(who, domain=FINANCE)
    assert response.status_code in (401, 403)
    assert "main.sales" not in response.text


def test_a_preview_writes_nothing() -> None:
    env = make_env(connector=True)
    env.preview(STEWARD)
    assert env.unity is not None and env.unity.writes == []
