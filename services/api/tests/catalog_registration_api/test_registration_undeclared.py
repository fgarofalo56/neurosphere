"""PRP-76 item 4: ``GET /catalog/undeclared-agents`` lists telemetry drafts only."""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    STEWARD_BOTH,
    STEWARD_FINANCE,
    agent_doc,
    agent_id,
    make_edge,
)
from neurosphere_api.catalog.undeclared import service as undeclared_service
from undeclared_support import (  # pyright: ignore[reportMissingImports]
    UNDECLARED,
    draft_doc,
    make_undeclared_api,
)


def _get(api: Any, who: str | None, **params: Any) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.get(UNDECLARED, params=params, headers=headers)


def test_lists_telemetry_drafts_with_first_and_last_seen_from_edges() -> None:
    api = make_undeclared_api()
    api.seed(draft_doc("ghost"), agent_doc("peer"))
    api.seed_edges(
        make_edge(
            "e1",
            "ghost",
            "peer",
            FINANCE,
            first_observed="2026-10-02T00:00:00Z",
            last_observed="2026-10-05T00:00:00Z",
        ),
        make_edge(
            "e2",
            "peer",
            "ghost",
            FINANCE,
            first_observed="2026-10-01T00:00:00Z",
            last_observed="2026-10-09T00:00:00Z",
        ),
    )
    response = _get(api, STEWARD_FINANCE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["truncated"] is False
    assert body["total"] == 1
    row = body["items"][0]
    assert row["entity_id"] == agent_id("ghost")
    assert row["domain_id"] == FINANCE
    assert row["discovery_rule"] == "span-agent-invoke"
    assert row["first_seen"] == "2026-10-01T00:00:00Z"
    assert row["last_seen"] == "2026-10-09T00:00:00Z"
    stored = api.stored(agent_id("ghost"))
    assert stored is not None
    assert row["etag"] == stored.etag.root
    assert row["version"] == 1


def test_draft_without_edges_has_null_seen() -> None:
    api = make_undeclared_api()
    api.seed(draft_doc("lonely"))
    row = _get(api, STEWARD_FINANCE).json()["items"][0]
    assert row["first_seen"] is None
    assert row["last_seen"] is None


def test_registered_deprecated_and_non_telemetry_drafts_are_absent() -> None:
    api = make_undeclared_api()
    api.seed(
        draft_doc("ghost"),
        draft_doc("registered", lifecycle_status="active"),
        draft_doc("retired", lifecycle_status="deprecated"),
        agent_doc("manual", lifecycle_status="draft"),
        draft_doc("other-source", attributes={"discovered_from": "import"}),
    )
    body = _get(api, STEWARD_FINANCE).json()
    assert [i["entity_id"] for i in body["items"]] == [agent_id("ghost")]


def test_other_domain_agents_are_absent_and_domain_filter_narrows() -> None:
    api = make_undeclared_api()
    api.seed(draft_doc("fin"), draft_doc("ops", OPERATIONS))
    mine = _get(api, STEWARD_FINANCE).json()
    assert [i["entity_id"] for i in mine["items"]] == [agent_id("fin")]
    both = _get(api, STEWARD_BOTH).json()
    assert {i["entity_id"] for i in both["items"]} == {agent_id("fin"), agent_id("ops")}
    narrowed = _get(api, STEWARD_BOTH, domain_id=OPERATIONS).json()
    assert [i["entity_id"] for i in narrowed["items"]] == [agent_id("ops")]
    outside = _get(api, STEWARD_FINANCE, domain_id=OPERATIONS).json()
    assert outside["items"] == []
    assert outside["truncated"] is False


def test_other_customer_agents_are_absent() -> None:
    api = make_undeclared_api()
    api.seed(draft_doc("ours"))
    # Insert straight into the backend: the repository itself refuses a foreign customer.
    backend: Any = api.repo._backend  # pyright: ignore[reportAttributeAccessIssue]
    template = copy.deepcopy(
        next(d for d in backend._docs.values() if d.get("ref") == agent_id("ours"))
    )
    alien = "commercial:other:foundry:agent:alien"
    template.update(id=template["id"].replace(agent_id("ours"), alien), ref=alien)
    template["customer_id"] = "other"
    template["body"].update(id=alien, customer_id="other")
    asyncio.run(backend.insert(template))
    body = _get(api, STEWARD_BOTH).json()
    assert [i["entity_id"] for i in body["items"]] == [agent_id("ours")]


def test_truncated_when_the_entity_scan_cap_is_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    api = make_undeclared_api()
    api.seed(*(draft_doc(f"d{n}") for n in range(5)))
    monkeypatch.setattr(undeclared_service, "MAX_SCAN_PAGES", 1)
    monkeypatch.setattr(undeclared_service, "MAX_PAGE_SIZE", 2)
    body = _get(api, STEWARD_FINANCE).json()
    assert body["truncated"] is True
    assert body["max_scan_pages"] == 1
    assert body["total"] == 2


def test_truncated_when_an_edge_scan_cap_is_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    api = make_undeclared_api()
    api.seed(draft_doc("ghost"), agent_doc("peer"))
    api.seed_edges(*(make_edge(f"e{n}", "ghost", "peer", FINANCE) for n in range(3)))
    monkeypatch.setattr(undeclared_service, "MAX_SCAN_PAGES", 1)
    monkeypatch.setattr(undeclared_service, "MAX_PAGE_SIZE", 2)
    body = _get(api, STEWARD_FINANCE).json()
    assert body["truncated"] is True
    assert body["items"][0]["first_seen"] is not None


def test_row_cap_sets_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    api = make_undeclared_api()
    api.seed(*(draft_doc(f"d{n}") for n in range(3)))
    monkeypatch.setattr(undeclared_service, "MAX_ROWS", 2)
    body = _get(api, STEWARD_FINANCE).json()
    assert body["truncated"] is True
    assert body["total"] == 2


def test_no_credentials_is_rejected() -> None:
    api = make_undeclared_api()
    assert _get(api, None).status_code in (401, 403)
