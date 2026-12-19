"""PRP-118 AC2: declaring a run-as identity creates a declared identity and an asserted runs_as
edge, is audited, reuses the entity on repeat and ignores body scope."""

from __future__ import annotations

import asyncio

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    OPERATIONS,
)
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    STEWARD_FINANCE,
    STEWARD_MIXED,
    VIEWER,
    agent_id,
    owner_id,
)
from identity_api_support import (  # pyright: ignore[reportMissingImports]
    CLIENT,
    RESOURCE,
    body,
    denial_reasons,
    edges,
    run_as,
    seeded,
)
from neurosphere_core.catalog.identity import runs_as_edge_id, workload_identity_id

IDENTITY_ID = workload_identity_id("commercial", "contoso", client_id=CLIENT)


def test_declare_creates_identity_and_edge_and_audits() -> None:
    api = seeded()
    response = run_as(api, STEWARD_FINANCE, body())
    assert response.status_code == 201, response.text
    out = response.json()
    assert out["identity_created"] is True and out["edge_created"] is True
    assert out["identity"]["id"] == IDENTITY_ID
    assert out["identity"]["discovery"] == "declared"
    assert out["identity"]["domain_id"] == FINANCE
    assert out["edge"]["status"] == "asserted"
    assert out["edge"]["provenance"]["method"] == "declared"
    assert out["edge"]["id"] == runs_as_edge_id(
        "commercial", "contoso", agent_id("bot"), IDENTITY_ID
    )
    records = asyncio.run(api.audit_records())
    ops = [(r.operation, r.kind) for r in records]
    assert ("catalog.identity_declare", "before") in ops
    assert ("catalog.identity_declare", "after") in ops


def test_repeat_reuses_entity_and_edge() -> None:
    api = seeded()
    assert run_as(api, STEWARD_FINANCE, body()).status_code == 201
    again = run_as(api, STEWARD_FINANCE, body(display_name="another name"))
    assert again.status_code == 200, again.text
    assert again.json()["identity_created"] is False
    assert again.json()["edge_created"] is False
    assert again.json()["identity"]["display_name"] != "another name"
    assert len(edges(api, agent_id("bot"))) == 1


def test_client_id_wins_and_case_is_normalised() -> None:
    api = seeded()
    first = run_as(api, STEWARD_FINANCE, body(client_id=CLIENT.upper(), resource_id=RESOURCE))
    assert first.status_code == 201, first.text
    assert first.json()["identity"]["id"] == IDENTITY_ID
    assert first.json()["identity"]["client_id"] == CLIENT


def test_resource_only_identity() -> None:
    api = seeded()
    response = run_as(api, STEWARD_FINANCE, body(client_id=None, resource_id=RESOURCE))
    assert response.status_code == 201, response.text
    assert response.json()["identity"]["id"] == workload_identity_id(
        "commercial", "contoso", resource_id=RESOURCE
    )


def test_body_scope_keys_are_ignored() -> None:
    api = seeded()
    payload = body(
        cloud="government", customer_id="fabrikam", domain_id=OPERATIONS, status="inferred"
    )
    response = run_as(api, STEWARD_FINANCE, payload)
    assert response.status_code == 201, response.text
    identity = response.json()["identity"]
    assert (identity["cloud"], identity["customer_id"], identity["domain_id"]) == (
        "commercial",
        "contoso",
        FINANCE,
    )
    assert response.json()["edge"]["status"] == "asserted"


@pytest.mark.parametrize(
    ("who", "payload", "domain", "status", "reason"),
    [
        (VIEWER, body(), FINANCE, 403, None),
        (STEWARD_MIXED, body(agent_id("opsbot")), OPERATIONS, 403, "domain_not_curatable"),
        (STEWARD_FINANCE, body(agent_id("opsbot")), FINANCE, 404, "subject_not_found"),
        (STEWARD_FINANCE, body(owner_id("team")), FINANCE, 422, "subject_type_not_allowed"),
        (
            STEWARD_FINANCE,
            body("commercial:fabrikam:foundry:agent:bot"),
            FINANCE,
            403,
            "scope_mismatch",
        ),
        (STEWARD_FINANCE, body(client_id="not-a-guid"), FINANCE, 422, "invalid_identity_ref"),
        (STEWARD_FINANCE, body(client_id=None), FINANCE, 422, "invalid_identity_ref"),
        (
            STEWARD_FINANCE,
            body(client_id=None, resource_id="/tenants/x"),
            FINANCE,
            422,
            "invalid_identity_ref",
        ),
        (STEWARD_FINANCE, body(identity_kind="entra_agent_id"), FINANCE, 422, None),
    ],
)
def test_refusals_store_nothing(
    who: str, payload: dict[str, object], domain: str, status: int, reason: str | None
) -> None:
    api = seeded()
    response = run_as(api, who, payload, domain=domain)
    assert response.status_code == status, response.text
    if reason is not None:
        assert response.json()["reason"] == reason
    assert edges(api, agent_id("bot")) == [] and edges(api, agent_id("opsbot")) == []
    assert api.stored(IDENTITY_ID) is None


def test_refusal_writes_a_denial_record() -> None:
    api = seeded()
    run_as(api, STEWARD_FINANCE, body(client_id="not-a-guid"))
    assert "invalid_identity_ref" in denial_reasons(api)


def test_identity_owned_by_an_unreadable_domain_is_a_conflict_without_detail() -> None:
    api = seeded()
    # A steward of both domains declares the identity for the operations agent first.
    from catalog_api_helpers import STEWARD_BOTH  # pyright: ignore[reportMissingImports]

    first = run_as(api, STEWARD_BOTH, body(agent_id("opsbot")), domain=OPERATIONS)
    assert first.status_code == 201, first.text
    clash = run_as(api, STEWARD_FINANCE, body())
    assert clash.status_code == 409, clash.text
    assert clash.json()["reason"] == "identity_not_in_scope"
    assert OPERATIONS not in clash.text
    assert NS in agent_id("bot")
    assert edges(api, agent_id("bot")) == []
