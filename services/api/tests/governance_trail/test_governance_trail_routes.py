"""Governance trail route: authorization (403 / 404), the audited read, secrecy (PRP-109 item 2).

* ``audit.read`` is checked on the VIOLATION'S domain, resolved first from the caller's own
  domains: an id outside them is 404 (like an unknown one), a violation of a domain the caller is a
  member of without ``audit.read`` is 403;
* the read is itself audited (``governance.trail_read``) and the record carries no content;
* the route is on the permission inventory like every other.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from governance_trail_world import SENTINEL, Include, Seeded, populate  # pyright: ignore[reportMissingImports]
from govpolicy_api_harness import (  # pyright: ignore[reportMissingImports]
    ADMIN,
    AUDITOR,
    FINANCE,
    INVESTIGATOR,
    OPS_STEWARD,
    STEWARD,
    VIEWER,
    GovWorld,
)
from neurosphere_api.authz.routes import route_inventory

URL = "/api/v1/governance/trail"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> GovWorld:
    return GovWorld.build(monkeypatch)


@pytest.fixture
def seeded(world: GovWorld, monkeypatch: pytest.MonkeyPatch) -> Seeded:
    return asyncio.run(populate(world, monkeypatch, Include()))


def _get(world: GovWorld, who: str | None, violation_id: str) -> object:
    headers = {} if who is None else world.auth(who)
    return world.client.get(URL, params={"violation_id": violation_id}, headers=headers)


def test_the_auditor_reads_the_trail(world: GovWorld, seeded: Seeded) -> None:
    response = _get(world, AUDITOR, seeded.violation_id)
    assert response.status_code == 200, response.text  # pyright: ignore[reportAttributeAccessIssue]


@pytest.mark.parametrize("who", [STEWARD, VIEWER, ADMIN, INVESTIGATOR])
def test_a_member_without_audit_read_on_the_domain_is_403(
    world: GovWorld, seeded: Seeded, who: str
) -> None:
    response = _get(world, who, seeded.violation_id)
    assert response.status_code == 403, response.text  # pyright: ignore[reportAttributeAccessIssue]
    assert response.json()["code"] == "forbidden"  # pyright: ignore[reportAttributeAccessIssue]
    assert SENTINEL not in response.text  # pyright: ignore[reportAttributeAccessIssue]


def test_a_violation_of_a_domain_outside_the_callers_roles_is_404(
    world: GovWorld, seeded: Seeded
) -> None:
    # OPS_STEWARD holds a role only in OPERATIONS; the violation lives in FINANCE.
    response = _get(world, OPS_STEWARD, seeded.violation_id)
    assert response.status_code == 404, response.text  # pyright: ignore[reportAttributeAccessIssue]
    assert response.json()["reason"] == "violation_not_found"  # pyright: ignore[reportAttributeAccessIssue]


def test_an_unknown_id_is_404_like_an_out_of_scope_one(world: GovWorld, seeded: Seeded) -> None:
    unknown = _get(world, AUDITOR, str(uuid.uuid4()))
    hidden = _get(world, OPS_STEWARD, seeded.violation_id)
    assert unknown.status_code == hidden.status_code == 404  # pyright: ignore[reportAttributeAccessIssue]
    assert unknown.json()["reason"] == hidden.json()["reason"]  # pyright: ignore[reportAttributeAccessIssue]


@pytest.mark.parametrize("bad", ["", "not-a-uuid", "../../etc", "A" * 36, "1" * 200])
def test_the_violation_id_is_required_and_pattern_validated(
    world: GovWorld, seeded: Seeded, bad: str
) -> None:
    assert _get(world, AUDITOR, bad).status_code == 422  # pyright: ignore[reportAttributeAccessIssue]
    missing = world.client.get(URL, headers=world.auth(AUDITOR))
    assert missing.status_code == 422


def test_an_unauthenticated_call_is_401(world: GovWorld, seeded: Seeded) -> None:
    assert _get(world, None, seeded.violation_id).status_code == 401  # pyright: ignore[reportAttributeAccessIssue]


def test_the_read_is_audited_and_the_record_carries_no_content(
    world: GovWorld, seeded: Seeded
) -> None:
    before = world.operations().count("governance.trail_read")
    response = _get(world, AUDITOR, seeded.violation_id)
    assert response.status_code == 200  # pyright: ignore[reportAttributeAccessIssue]
    assert world.operations().count("governance.trail_read") == before + 1

    documents = seeded.audit_store.raw_documents(seeded.domain_chain)
    reads = [d for d in documents if d["operation"] == "governance.trail_read"]
    assert len(reads) == 1
    record = reads[0]
    assert record["subject"]["target"]["canonical_id"] == FINANCE
    assert record["actor"]["principal_pseudonym"]
    serialized = str(record)
    assert SENTINEL not in serialized
    assert seeded.violation_id not in serialized  # the audit record names the domain, not the item


def test_a_denied_read_is_recorded_as_a_denial_not_a_read(world: GovWorld, seeded: Seeded) -> None:
    before = world.operations().count("governance.trail_read")
    assert _get(world, STEWARD, seeded.violation_id).status_code == 403  # pyright: ignore[reportAttributeAccessIssue]
    assert world.operations().count("governance.trail_read") == before


def test_the_openapi_document_has_no_interaction_content_field(
    world: GovWorld, seeded: Seeded
) -> None:
    schema = world.client.get("/openapi.json")
    if schema.status_code == 200:  # docs may be disabled in this composition
        assert SENTINEL not in schema.text


def test_the_route_is_in_the_permission_inventory_as_audit_read(
    world: GovWorld, seeded: Seeded
) -> None:
    entries = [e for e in route_inventory(world.composed.app) if e.path == URL]
    assert entries
    assert {m for e in entries for m in e.methods} == {"GET"}
    assert all(e.permissions == ("audit.read",) for e in entries)
