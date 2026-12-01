"""PRP-76 item 3: the edge-assert route creates declared edges, idempotently and audited."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    STEWARD_BOTH,
    STEWARD_FINANCE,
    VIEWER,
    Api,
    agent_doc,
    agent_id,
    example,
    owner_doc,
    owner_id,
)
from neurosphere_core.catalog import CatalogEdge
from registration_support import (  # pyright: ignore[reportMissingImports]
    EDGE_ASSERTIONS,
    make_edge_api,
)


def grounding_id(name: str) -> str:
    return f"{NS}:foundry:grounding_source:{name}"


def tool_id(name: str) -> str:
    return f"{NS}:foundry:tool:{name}"


def _doc(name: str, kind: str, domain: str = FINANCE) -> dict[str, Any]:
    raw = example(f"{kind}.minimal-and-typical.json")
    raw.update(id=f"{NS}:foundry:{kind}:{name}", domain_id=domain, display_name=name)
    return raw


def seeded() -> Api:
    api = make_edge_api()
    api.seed(
        agent_doc("bot", FINANCE),
        owner_doc("team", FINANCE),
        _doc("docs", "grounding_source"),
        _doc("lookup", "tool"),
        _doc("orders", "service"),
    )
    return api


def assertion(relation: str, source: str, target: str) -> dict[str, str]:
    return {"relation_type": relation, "source_id": source, "target_id": target}


def post(api: Api, who: str | None, body: Any) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.post(EDGE_ASSERTIONS, json=body, headers=headers)


def stored_edge(api: Api, edge_id: str) -> CatalogEdge | None:
    async def run() -> CatalogEdge | None:
        return await api.repo.get_edge(await api.scope_of(STEWARD_BOTH), edge_id)

    return asyncio.run(run())


CASES = [
    ("owned_by", agent_id("bot"), owner_id("team")),
    ("owned_by", tool_id("lookup"), owner_id("team")),
    ("owned_by", f"{NS}:foundry:service:orders", owner_id("team")),
    ("reads", agent_id("bot"), grounding_id("docs")),
    ("writes", agent_id("bot"), grounding_id("docs")),
]


@pytest.mark.parametrize(("relation", "source", "target"), CASES)
def test_each_allowlisted_relation_creates_a_declared_asserted_edge(
    relation: str, source: str, target: str
) -> None:
    api = seeded()
    response = post(api, STEWARD_FINANCE, assertion(relation, source, target))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] is True
    edge = body["edge"]
    assert edge["relation_type"] == relation
    assert (edge["source_id"], edge["target_id"]) == (source, target)
    assert edge["provenance"]["method"] == "declared"
    assert edge["status"] == "asserted"
    assert edge["confidence"] == 1.0
    assert edge["domain_id"] == FINANCE
    assert edge["lock"] == {"locked": False, "reason": None, "expiry": None, "actor": None}
    assert edge["validity"]["valid_to"] is None
    assert len(edge["evidence_ids"]) == 1
    assert edge["evidence_ids"][0].startswith("declared:corr-")
    assert edge["id"].startswith(f"{NS}:foundry:{relation}:")
    assert stored_edge(api, edge["id"]) is not None


def test_replay_returns_the_same_edge_unchanged() -> None:
    api = seeded()
    body = assertion("owned_by", agent_id("bot"), owner_id("team"))
    first = post(api, STEWARD_FINANCE, body)
    assert first.status_code == 201
    before = stored_edge(api, first.json()["edge"]["id"])
    second = post(api, STEWARD_FINANCE, body)
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["edge"] == first.json()["edge"]
    after = stored_edge(api, first.json()["edge"]["id"])
    assert before is not None and after is not None
    assert after.evidence_ids == before.evidence_ids
    assert after.etag == before.etag
    assert after.version == before.version


def test_distinct_pairs_get_distinct_edge_ids() -> None:
    api = seeded()
    api.seed(owner_doc("second", FINANCE))
    one = post(api, STEWARD_FINANCE, assertion("owned_by", agent_id("bot"), owner_id("team")))
    two = post(api, STEWARD_FINANCE, assertion("owned_by", agent_id("bot"), owner_id("second")))
    assert one.json()["edge"]["id"] != two.json()["edge"]["id"]


def test_success_writes_before_and_after_audit_records() -> None:
    api = seeded()
    response = post(api, STEWARD_FINANCE, assertion("reads", agent_id("bot"), grounding_id("docs")))
    assert response.status_code == 201
    records = asyncio.run(api.audit_records())
    assert [r.kind for r in records] == ["before", "after"]
    assert {r.operation for r in records} == {"catalog.edge_assert"}
    assert records[1].outcome is not None
    assert records[1].outcome.verified is True
    assert records[1].outcome.detail == "reads:created"
    edge_id = response.json()["edge"]["id"]
    assert records[1].subject is not None
    assert records[1].subject.target.canonical_id == edge_id


def test_replay_writes_no_second_mutation() -> None:
    api = seeded()
    body = assertion("reads", agent_id("bot"), grounding_id("docs"))
    post(api, STEWARD_FINANCE, body)
    post(api, STEWARD_FINANCE, body)
    assert len(asyncio.run(api.audit_records())) == 2


def test_viewer_and_anonymous_cannot_assert() -> None:
    api = seeded()
    body = assertion("reads", agent_id("bot"), grounding_id("docs"))
    assert post(api, VIEWER, body).status_code == 403
    assert post(api, None, body).status_code == 401


def test_unknown_body_field_is_rejected() -> None:
    api = seeded()
    body = {**assertion("reads", agent_id("bot"), grounding_id("docs")), "domain_id": FINANCE}
    assert post(api, STEWARD_FINANCE, body).status_code == 422


def test_concurrent_create_conflict_returns_the_existing_edge() -> None:
    api = seeded()
    body = assertion("reads", agent_id("bot"), grounding_id("docs"))
    winner = post(api, STEWARD_FINANCE, body)
    assert winner.status_code == 201
    real_get = api.repo.get_edge
    calls = {"n": 0}

    async def stale_first(scope: Any, edge_id: str) -> Any:
        # The pre-check misses (the other request had not written yet); the re-read finds it.
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_get(scope, edge_id)

    api.repo.get_edge = stale_first  # type: ignore[method-assign]
    raced = post(api, STEWARD_FINANCE, body)
    assert raced.status_code == 200, raced.text
    assert raced.json()["created"] is False
    assert raced.json()["edge"]["id"] == winner.json()["edge"]["id"]
