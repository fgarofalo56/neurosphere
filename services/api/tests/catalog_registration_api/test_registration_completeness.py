"""PRP-76 item 4: ``GET /catalog/completeness`` over active agents in the caller's scope."""

from __future__ import annotations

from typing import Any

import pytest
from authz.authz_helpers import OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    STEWARD_BOTH,
    STEWARD_FINANCE,
    agent_doc,
)
from neurosphere_api.catalog.undeclared import service as undeclared_service
from undeclared_support import (  # pyright: ignore[reportMissingImports]
    COMPLETENESS,
    draft_doc,
    make_undeclared_api,
    owned_by_edge,
    put_edges,
    version_doc,
)


def _get(api: Any, who: str | None) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.get(COMPLETENESS, headers=headers)


def _mixed() -> Any:
    """Five active agents: full, owner only, version only, tags only, bare; plus a full draft."""
    api = make_undeclared_api()
    api.seed(
        agent_doc("full", lifecycle_status="active", capabilities=["search"]),
        agent_doc("owner-only", lifecycle_status="active", capabilities=[]),
        agent_doc("version-only", lifecycle_status="active", capabilities=[]),
        agent_doc("tags-only", lifecycle_status="active", capabilities=["chat"]),
        agent_doc("bare", lifecycle_status="active", capabilities=[]),
        draft_doc("draft", capabilities=["search"]),
        version_doc("full-v1", "full", "1.2.3"),
        version_doc("version-only-v1", "version-only", "0.1.0"),
        version_doc("draft-v1", "draft", "1.0.0"),
        version_doc("bare-v1", "bare", None),
    )
    put_edges(
        api,
        owned_by_edge("o1", "full"),
        owned_by_edge("o2", "owner-only"),
        owned_by_edge("o3", "draft"),
    )
    return api


def test_counts_and_ratios_for_a_mixed_set_exclude_drafts() -> None:
    api = _mixed()
    response = _get(api, STEWARD_FINANCE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 5
    assert body["truncated"] is False
    metrics = body["metrics"]
    assert (metrics["owner"]["count"], metrics["owner"]["ratio"]) == (2, 0.4)
    assert (metrics["version_label"]["count"], metrics["version_label"]["ratio"]) == (2, 0.4)
    assert (metrics["capability_tags"]["count"], metrics["capability_tags"]["ratio"]) == (2, 0.4)
    assert (metrics["all_three"]["count"], metrics["all_three"]["ratio"]) == (1, 0.2)
    assert all(m["status"] == "available" for m in metrics.values())
    assert body["ratio"] == metrics["all_three"]["ratio"] == 0.2


def test_version_metric_uses_agent_version_semver_and_says_so() -> None:
    api = _mixed()
    metric = _get(api, STEWARD_FINANCE).json()["metrics"]["version_label"]
    # "bare" has a version with no semver: it does not count.
    assert metric["count"] == 2
    assert "semver" in metric["basis"]
    assert "AgentVersion" in metric["basis"]


def test_ended_owner_edge_does_not_count() -> None:
    api = make_undeclared_api()
    api.seed(agent_doc("a", lifecycle_status="active"), agent_doc("b", lifecycle_status="active"))
    ended = {"valid_from": "2026-01-01T00:00:00Z", "valid_to": "2026-02-01T00:00:00Z"}
    put_edges(api, owned_by_edge("live", "a"), owned_by_edge("gone", "b", validity=ended))
    owner = _get(api, STEWARD_FINANCE).json()["metrics"]["owner"]
    assert owner["count"] == 1


def test_null_ratios_when_there_are_no_agents() -> None:
    api = make_undeclared_api()
    api.seed(draft_doc("only-draft"))
    body = _get(api, STEWARD_FINANCE).json()
    assert body["total"] == 0
    assert body["ratio"] is None
    for metric in body["metrics"].values():
        assert metric["status"] == "available"
        assert metric["count"] == 0
        assert metric["ratio"] is None


def test_scope_limits_the_agents_counted() -> None:
    api = make_undeclared_api()
    api.seed(
        agent_doc("fin", lifecycle_status="active"),
        agent_doc("ops", OPERATIONS, lifecycle_status="active"),
    )
    assert _get(api, STEWARD_FINANCE).json()["total"] == 1
    assert _get(api, STEWARD_BOTH).json()["total"] == 2


def test_truncated_with_the_scan_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    api = make_undeclared_api()
    api.seed(*(agent_doc(f"a{n}", lifecycle_status="active") for n in range(5)))
    monkeypatch.setattr(undeclared_service, "MAX_SCAN_PAGES", 1)
    monkeypatch.setattr(undeclared_service, "MAX_PAGE_SIZE", 2)
    body = _get(api, STEWARD_FINANCE).json()
    assert body["truncated"] is True
    assert body["max_scan_pages"] == 1
    assert body["scanned"] == body["total"] == 2


def test_missing_capabilities_field_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _mixed()
    monkeypatch.setattr(undeclared_service, "agent_fields", lambda: {"display_name": None})
    metrics = _get(api, STEWARD_FINANCE).json()["metrics"]
    tags = metrics["capability_tags"]
    assert tags["status"] == "unavailable"
    assert tags["reason"] == "agent_capabilities_field_absent"
    assert tags["count"] is None
    assert tags["ratio"] is None
    assert metrics["all_three"]["status"] == "unavailable"
    assert metrics["owner"]["status"] == "available"
    assert _get(api, STEWARD_FINANCE).json()["ratio"] is None


def test_missing_semver_field_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _mixed()
    monkeypatch.setattr(undeclared_service, "agent_version_fields", lambda: {"agent_id": None})
    metrics = _get(api, STEWARD_FINANCE).json()["metrics"]
    assert metrics["version_label"]["status"] == "unavailable"
    assert metrics["version_label"]["reason"] == "agent_version_semver_field_absent"
    assert metrics["all_three"]["status"] == "unavailable"
    assert metrics["capability_tags"]["status"] == "available"


def test_no_credentials_is_rejected() -> None:
    api = make_undeclared_api()
    assert _get(api, None).status_code in (401, 403)
