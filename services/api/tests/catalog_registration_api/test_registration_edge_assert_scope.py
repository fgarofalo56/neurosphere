"""PRP-76 item 3: refusals of the edge-assert route are reason-coded, audited and store nothing."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    STEWARD_BOTH,
    STEWARD_FINANCE,
    STEWARD_MIXED,
    Api,
    agent_doc,
    agent_id,
    example,
    owner_doc,
    owner_id,
)
from neurosphere_core.catalog import EdgeFilter
from neurosphere_core.paging import PageRequest
from registration_support import (  # pyright: ignore[reportMissingImports]
    EDGE_ASSERTIONS,
    make_edge_api,
)


def _grounding(name: str, domain: str = FINANCE) -> dict[str, Any]:
    raw = example("grounding_source.minimal-and-typical.json")
    raw.update(id=f"{NS}:foundry:grounding_source:{name}", domain_id=domain, display_name=name)
    return raw


def seeded() -> Api:
    api = make_edge_api()
    api.seed(
        agent_doc("bot", FINANCE),
        agent_doc("opsbot", OPERATIONS),
        owner_doc("team", FINANCE),
        owner_doc("opsteam", OPERATIONS),
        _grounding("docs"),
    )
    return api


def body_of(relation: str, source: str, target: str) -> dict[str, str]:
    return {"relation_type": relation, "source_id": source, "target_id": target}


def post(api: Api, who: str, body: Any) -> Any:
    return api.h.client.post(EDGE_ASSERTIONS, json=body, headers=api.h.auth(who))


def edge_count(api: Api) -> int:
    async def run() -> int:
        scope = await api.scope_of(STEWARD_BOTH)
        page = await api.repo.list_edges_by_node(
            scope, agent_id("bot"), "both", EdgeFilter(), PageRequest(page_size=100)
        )
        other = await api.repo.list_edges_by_node(
            scope, agent_id("opsbot"), "both", EdgeFilter(), PageRequest(page_size=100)
        )
        return len(page.items) + len(other.items)

    return asyncio.run(run())


def denial_reasons(api: Api, chain: str = "contoso.finance") -> list[str]:
    records = asyncio.run(api.audit_records(chain))
    return [r.denial.reason for r in records if r.kind == "denied" and r.denial is not None]


def refused(
    api: Api, who: str, body: Any, status: int, reason: str, chain: str | None = None
) -> None:
    response = post(api, who, body)
    assert response.status_code == status, response.text
    assert response.json()["reason"] == reason, response.text
    assert edge_count(api) == 0
    assert reason in denial_reasons(api, chain or "contoso.finance")


def test_relation_outside_the_allowlist_is_422() -> None:
    api = seeded()
    refused(
        api,
        STEWARD_FINANCE,
        body_of("invokes", agent_id("bot"), agent_id("bot")),
        422,
        "relation_not_allowed",
    )


@pytest.mark.parametrize(
    ("relation", "source", "target", "reason"),
    [
        ("owned_by", agent_id("bot"), agent_id("bot"), "target_type_not_allowed"),
        ("owned_by", owner_id("team"), owner_id("team"), "source_type_not_allowed"),
        ("reads", agent_id("bot"), owner_id("team"), "target_type_not_allowed"),
        (
            "writes",
            owner_id("team"),
            f"{NS}:foundry:grounding_source:docs",
            "source_type_not_allowed",
        ),
    ],
)
def test_wrong_entity_type_is_422(relation: str, source: str, target: str, reason: str) -> None:
    api = seeded()
    refused(api, STEWARD_FINANCE, body_of(relation, source, target), 422, reason)


def test_malformed_id_is_422() -> None:
    api = seeded()
    refused(
        api,
        STEWARD_FINANCE,
        body_of("owned_by", "not-an-id", owner_id("team")),
        422,
        "invalid_entity_id",
    )


def test_source_domain_not_curatable_is_403_with_a_denial_and_nothing_stored() -> None:
    api = seeded()
    # STEWARD_MIXED curates FINANCE but only views OPERATIONS.
    refused(
        api,
        STEWARD_MIXED,
        body_of("owned_by", agent_id("opsbot"), owner_id("opsteam")),
        403,
        "domain_not_curatable",
        chain="contoso.operations",
    )


def test_missing_and_out_of_scope_source_answer_the_same_404() -> None:
    api = seeded()
    gone = body_of("owned_by", agent_id("ghost"), owner_id("team"))
    hidden = body_of("owned_by", agent_id("opsbot"), owner_id("team"))
    for body in (gone, hidden):
        response = post(api, STEWARD_FINANCE, body)
        assert response.status_code == 404, response.text
        assert response.json()["reason"] == "source_not_found"
    assert edge_count(api) == 0


def test_unreadable_or_missing_target_is_404_and_audited() -> None:
    api = seeded()
    hidden = body_of("owned_by", agent_id("bot"), owner_id("opsteam"))
    missing = body_of("owned_by", agent_id("bot"), owner_id("ghost"))
    for body in (hidden, missing):
        response = post(api, STEWARD_FINANCE, body)
        assert response.status_code == 404, response.text
        assert response.json()["reason"] == "target_not_found"
    assert edge_count(api) == 0
    assert denial_reasons(api) == ["target_not_found", "target_not_found"]


@pytest.mark.parametrize(
    "foreign",
    [
        "commercial:fabrikam:foundry:owner:team",
        "government:contoso:foundry:owner:team",
    ],
)
def test_other_customer_or_cloud_in_the_body_is_403_with_a_denial(foreign: str) -> None:
    api = seeded()
    refused(
        api, STEWARD_FINANCE, body_of("owned_by", agent_id("bot"), foreign), 403, "scope_mismatch"
    )
    records = asyncio.run(api.audit_records())
    denied = [r for r in records if r.kind == "denied"]
    assert denied and all(r.subject is None for r in denied)


def test_foreign_source_is_403_too() -> None:
    api = seeded()
    foreign = "commercial:fabrikam:foundry:agent:bot"
    refused(
        api, STEWARD_FINANCE, body_of("owned_by", foreign, owner_id("team")), 403, "scope_mismatch"
    )
