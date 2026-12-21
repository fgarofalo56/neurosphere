"""PRP-130 item 5: the evidence route (AC8)."""

from __future__ import annotations

import json

import pytest
from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from neurosphere_core.compliance.claims import scan_for_claims

from .attestation_api_support import (
    AUDITOR,
    BASE,
    OWNER,
    STEWARD,
    VIEWER,
    AttestationWorld,
    build,
)

EVIDENCE = f"{BASE}/domains/{FINANCE}/campaigns/q1/evidence"


@pytest.fixture
def world() -> AttestationWorld:
    return build()


def test_the_auditor_reads_counts_ids_and_a_digest(world: AttestationWorld) -> None:
    world.make_active_campaign()
    ids = world.seed_obligations()
    oid = ids["bot-1"]
    world.post(
        OWNER,
        f"{BASE}/domains/{FINANCE}/obligations/{oid}/attest",
        {"statement_code": "still_owned"},
        etag=world.etag(OWNER, oid),
    )
    response = world.get(AUDITOR, EVIDENCE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["counts"]["attested"] == 1 and body["counts"]["pending"] == 2
    assert body["sha256"].startswith("sha256:") and body["total"] == 3
    text = json.dumps(body)
    assert "Quarterly" not in text and "title" not in body
    assert scan_for_claims(text) == []


@pytest.mark.parametrize("who", [STEWARD, VIEWER])
def test_only_evidence_readers_get_it(world: AttestationWorld, who: str) -> None:
    world.make_active_campaign()
    assert world.get(who, EVIDENCE).status_code == 403


def test_an_unknown_campaign_is_404(world: AttestationWorld) -> None:
    assert world.get(AUDITOR, EVIDENCE).status_code == 404
