"""PRP-130 item 5: attesting through the routes, sealing and who may (AC2, AC3)."""

from __future__ import annotations

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]

from .attestation_api_support import (
    BASE,
    NOBODY,
    OTHER_OWNER,
    OUTSIDER,
    OWNER,
    STEWARD,
    VIEWER,
    AttestationWorld,
    build,
    person,
)

OBLIGATIONS = f"{BASE}/domains/{FINANCE}/obligations"


@pytest.fixture
def world() -> AttestationWorld:
    return build()


def _ready(world: AttestationWorld) -> dict[str, str]:
    world.make_active_campaign()
    return world.seed_obligations()


def _attest(world: AttestationWorld, who: str, oid: str, **body: object) -> object:
    payload = {"statement_code": "still_owned", **body}
    return world.post(who, f"{OBLIGATIONS}/{oid}/attest", payload, etag=world.etag(who, oid))


def test_the_person_owner_attests_and_the_attestor_is_the_caller(world: AttestationWorld) -> None:
    ids = _ready(world)
    response = _attest(world, OWNER, ids["bot-1"])
    assert response.status_code == 200, response.text  # type: ignore[attr-defined]
    body = response.json()  # type: ignore[attr-defined]
    assert body["status"] == "attested" and body["statement_code"] == "still_owned"
    assert body["attested_by"] == person(OWNER) and body["is_mine"] is True
    assert body["attested_at"]


def test_a_body_cannot_name_the_attestor(world: AttestationWorld) -> None:
    ids = _ready(world)
    refused = _attest(world, OWNER, ids["bot-1"], attested_by=person(VIEWER))
    assert refused.status_code == 422  # type: ignore[attr-defined]
    assert world.obligation(ids["bot-1"]).obligation.status == "pending"


def test_a_second_attestation_is_sealed_and_changes_nothing(world: AttestationWorld) -> None:
    ids = _ready(world)
    first = _attest(world, OWNER, ids["bot-1"])
    sealed_etag = first.headers["ETag"]  # type: ignore[attr-defined]
    second = world.post(
        OWNER,
        f"{OBLIGATIONS}/{ids['bot-1']}/attest",
        {"statement_code": "still_needed"},
        etag=sealed_etag,
    )
    assert second.status_code == 409
    assert second.json()["reason"] == "attestation_sealed"
    kept = world.obligation(ids["bot-1"])
    assert kept.etag == sealed_etag and kept.obligation.attestation.statement_code == "still_owned"


def test_a_correction_is_a_new_record_naming_the_earlier_one(world: AttestationWorld) -> None:
    ids = _ready(world)
    _attest(world, OWNER, ids["bot-1"])
    fixed = _attest(world, OWNER, ids["bot-1"], correct=True, statement_code="retire_requested")
    assert fixed.status_code == 200, fixed.text  # type: ignore[attr-defined]
    body = fixed.json()  # type: ignore[attr-defined]
    assert body["corrects"] == ids["bot-1"] and ids["bot-1"] in body["evidence_ids"]
    assert body["attestation_id"] != ids["bot-1"]


def test_if_match_is_required(world: AttestationWorld) -> None:
    ids = _ready(world)
    response = world.post(
        OWNER, f"{OBLIGATIONS}/{ids['bot-1']}/attest", {"statement_code": "still_owned"}
    )
    assert response.status_code == 422 and response.json()["reason"] == "precondition_required"


@pytest.mark.parametrize("who", [VIEWER, STEWARD, OTHER_OWNER])
def test_everyone_else_is_denied_for_a_person_owned_agent(
    world: AttestationWorld, who: str
) -> None:
    ids = _ready(world)
    response = _attest(world, who, ids["bot-1"])
    assert response.status_code == 403  # type: ignore[attr-defined]
    assert world.obligation(ids["bot-1"]).obligation.status == "pending"


def test_a_curator_attests_for_a_group_owned_agent(world: AttestationWorld) -> None:
    ids = _ready(world)
    assert _attest(world, STEWARD, ids["bot-3"]).status_code == 200  # type: ignore[attr-defined]
    assert _attest(world, VIEWER, ids["bot-3"]).status_code in (403, 409)  # type: ignore[attr-defined]


def test_the_statement_must_be_one_of_the_closed_set(world: AttestationWorld) -> None:
    ids = _ready(world)
    refused = _attest(world, OWNER, ids["bot-1"], statement_code="all_good")
    assert refused.status_code == 422  # type: ignore[attr-defined]


def test_no_role_and_another_domain_cannot_attest(world: AttestationWorld) -> None:
    ids = _ready(world)
    assert (
        world.post(
            NOBODY,
            f"{OBLIGATIONS}/{ids['bot-1']}/attest",
            {"statement_code": "still_owned"},
            etag='"x"',
        ).status_code
        == 403
    )
    foreign = world.post(
        OUTSIDER,
        f"{BASE}/domains/{OPERATIONS}/obligations/{ids['bot-1']}/attest",
        {"statement_code": "still_owned"},
        etag='"x"',
    )
    assert foreign.status_code == 404
    assert foreign.json()["reason"] == "attestation_not_found"
    assert any(a.reason == "attestation_not_found" for a in world.denials.attempts) or any(
        "not_found" in repr(r) for r in world.records("contoso.operations")
    )


def test_audit_holds_ids_and_codes_not_notes(world: AttestationWorld) -> None:
    ids = _ready(world)
    _attest(world, OWNER, ids["bot-1"], evidence_ids=["note-for-jane-roe"])
    text = repr(world.records())
    assert "attestation.record" in text and "jane" not in text.lower()
