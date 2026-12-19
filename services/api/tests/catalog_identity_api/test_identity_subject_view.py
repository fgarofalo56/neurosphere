"""PRP-118 AC9 (API part): the subject view lists run-as identities, entitlements and collection
state, hides out-of-scope targets, and writes one audited read with domains and count only."""

from __future__ import annotations

import asyncio
from typing import Any

from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    STEWARD_BOTH,
    STEWARD_FINANCE,
    VIEWER,
    Api,
    agent_id,
)
from identity_api_support import (  # pyright: ignore[reportMissingImports]
    CLIENT,
    body,
    grounding_doc,
    read,
    run_as,
    seeded,
)
from neurosphere_core.catalog.identity import (
    entitled_to_edge_id,
    entitlement_key,
    workload_identity_id,
)
from neurosphere_core.catalog.repo.documents import parse_edge

IDENTITY_ID = workload_identity_id("commercial", "contoso", client_id=CLIENT)
SCOPE = "/subscriptions/sub-synthetic-1/resourceGroups/rg-demo"


def _entitled(target: str, domain: str, role: str = "Storage Blob Data Reader") -> Any:
    key = entitlement_key("azure_role_assignment", role, SCOPE)
    stamp = "2026-12-10T08:00:00Z"
    return parse_edge(
        {
            "schema_version": "1.0.0",
            "id": entitled_to_edge_id("commercial", "contoso", IDENTITY_ID, target, key),
            "relation_type": "entitled_to",
            "version": 1,
            "etag": "e",
            "source_id": IDENTITY_ID,
            "target_id": target,
            "cloud": "commercial",
            "customer_id": "contoso",
            "domain_id": domain,
            "provenance": {"method": "import", "source_id": "entra-a", "recorded_at": stamp},
            "evidence_ids": [],
            "security_evidence_ids": [],
            "confidence": 1.0,
            "first_observed": stamp,
            "last_observed": stamp,
            "validity": {"valid_from": stamp, "valid_to": None},
            "status": "asserted",
            "lock": {"locked": False},
            "created_at": stamp,
            "updated_at": stamp,
            "entitlements": [
                {
                    "grant_kind": "azure_role_assignment",
                    "role_or_permission": role,
                    "role_definition_ref": None,
                    "scope_ref": SCOPE,
                    "plane": "data",
                    "access": "read",
                    "source": "arm",
                    "first_observed": stamp,
                    "last_observed": stamp,
                    "valid_to": None,
                    "access_reason": None,
                }
            ],
        }
    )


def world() -> Api:
    api = seeded()
    api.seed(grounding_doc("opsdocs", OPERATIONS))
    assert run_as(api, STEWARD_FINANCE, body()).status_code == 201

    async def add() -> None:
        scope = await api.scope_of(STEWARD_BOTH)
        await api.repo.put_edge(
            scope, _entitled(f"{NS}:foundry:grounding_source:docs", FINANCE), None
        )
        await api.repo.put_edge(
            scope, _entitled(f"{NS}:foundry:grounding_source:opsdocs", OPERATIONS), None
        )

    asyncio.run(add())
    return api


def test_view_lists_identity_entitlements_and_state() -> None:
    api = world()
    response = read(api, VIEWER, agent_id("bot"))
    assert response.status_code == 200, response.text
    out = response.json()
    (identity,) = out["identities"]
    assert identity["identity_id"] == IDENTITY_ID
    assert identity["discovery"] == "declared"
    assert identity["collection"] == "not_collected"  # no connector run yet: unknown, not "none"
    targets = [e["target_id"] for e in identity["entitlements"]]
    assert targets == [f"{NS}:foundry:grounding_source:docs"]  # operations target hidden
    row = identity["entitlements"][0]
    assert (row["plane"], row["access"], row["source"]) == ("data", "read", "arm")
    assert "opsdocs" not in response.text


def test_steward_of_both_sees_both_targets() -> None:
    api = world()
    out = read(api, STEWARD_BOTH, agent_id("bot")).json()
    assert len(out["identities"][0]["entitlements"]) == 2


def test_read_is_audited_with_domains_and_count_only() -> None:
    api = world()
    read(api, VIEWER, agent_id("bot"))
    records = asyncio.run(api.audit_records("contoso.finance"))
    mine = [r for r in records if r.operation == "catalog.identity_read"]
    assert len(mine) == 1
    dumped = mine[0].model_dump_json()
    assert FINANCE in dumped
    assert CLIENT not in dumped and "docs" not in dumped.replace(FINANCE, "")


def test_missing_wrong_domain_and_non_subject_are_404() -> None:
    api = world()
    for entity_id, domain in (
        (agent_id("nobody"), FINANCE),
        (agent_id("bot"), OPERATIONS),
        (agent_id("opsbot"), FINANCE),
        (f"{NS}:foundry:grounding_source:docs", FINANCE),
    ):
        response = read(api, VIEWER, entity_id, domain=domain)
        assert response.status_code == 404, (entity_id, domain, response.text)
        assert response.json()["reason"] == "subject_not_found"
