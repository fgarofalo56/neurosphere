"""Assessment draft, submit and review through the routes (PRP-127 criteria 4 and 5)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from authz.authz_helpers import FINANCE, principal_id_for  # pyright: ignore[reportMissingImports]
from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_core.errors import ForbiddenError, StaleVersionError
from neurosphere_core.risk import review_item_id_for

from risk_api.risk_api_support import ADMIN, CONTROL, STEWARD, VIEWER, RiskWorld, build, systems  # pyright: ignore[reportMissingImports]

SECTIONS = [
    {"section_id": "intended-use", "narrative": "Draft narrative.", "control_ids": [CONTROL]}
]


@pytest.fixture
def rw() -> RiskWorld:
    world = build()
    assert world.create().status_code == 201
    return world


def _assessments() -> str:
    return f"{systems()}/claims/assessments"


def _draft(rw: RiskWorld) -> dict[str, Any]:
    response = rw.post(ADMIN, _assessments(), {"sections": SECTIONS})
    assert response.status_code == 201, response.text
    return response.json()


def _version(body: dict[str, Any], version: int | None = None) -> str:
    return f"{_assessments()}/{body['assessment_id']}/versions/{version or body['version']}"


def _decide(rw: RiskWorld, item_id: str, who: str, decision: str) -> None:
    scope = rw.scope(who)
    contract = scope.to_contract()
    reviewer = Actor(
        principal_pseudonym=contract.principal.principal_pseudonym,
        principal_kind=contract.principal.principal_kind,
        on_behalf_of=None,
    )
    asyncio.run(
        rw.hitl.decide(
            item_id,
            principal_id_for(who),
            reviewer,
            decision,  # type: ignore[arg-type]
            "Reviewer reason text",
            None,
            datetime.fromtimestamp(rw.world.h.clock.now, UTC),
            "corr-review",
            scope_hash=scope.scope_hash,
        )
    )


def test_an_unknown_control_id_is_refused(rw: RiskWorld) -> None:
    body = {"sections": [{"section_id": "risks", "control_ids": ["zz-99"]}]}
    response = rw.post(ADMIN, _assessments(), body)
    assert response.status_code == 422
    assert response.json()["reason"] == "unknown_control_id"


def test_submit_review_and_seal(rw: RiskWorld) -> None:
    draft = _draft(rw)
    assert draft["authored_by"] == principal_id_for(ADMIN)
    submitted = rw.post(ADMIN, _version(draft) + "/submit", etag=draft["etag"])
    assert submitted.status_code == 200, submitted.text
    item_id = submitted.json()["review_item_id"]
    assert submitted.json()["assessment"]["status"] == "in_review"
    # The author cannot decide their own assessment, even as a curator.
    with pytest.raises(ForbiddenError):
        _decide(rw, item_id, ADMIN, "approved")
    _decide(rw, item_id, STEWARD, "approved")
    read = rw.get(VIEWER, _version(draft))
    assert read.status_code == 200, read.text
    sealed = read.json()
    assert sealed["status"] == "approved"
    assert sealed["decided_by"] == principal_id_for(STEWARD)
    assert sealed["approved_at"] is not None
    # Sealed: editing version 1 is refused; a change opens version 2.
    stale = rw.put(ADMIN, _version(draft), {"sections": SECTIONS}, etag=sealed["etag"])
    assert stale.status_code == 409
    nxt = rw.put(ADMIN, _version(draft, 2), {"sections": SECTIONS}, etag=sealed["etag"])
    assert nxt.status_code == 200, nxt.text
    assert nxt.json()["version"] == 2 and nxt.json()["status"] == "draft"


def test_a_rejection_returns_the_reason(rw: RiskWorld) -> None:
    draft = _draft(rw)
    submitted = rw.post(ADMIN, _version(draft) + "/submit", etag=draft["etag"]).json()
    _decide(rw, submitted["review_item_id"], STEWARD, "rejected")
    listed = rw.get(VIEWER, _assessments())
    assert listed.status_code == 200
    (only,) = listed.json()["items"]
    assert only["status"] == "rejected" and only["review_reason"] == "Reviewer reason text"


def test_only_the_author_submits(rw: RiskWorld) -> None:
    draft = _draft(rw)
    response = rw.post(STEWARD, _version(draft) + "/submit", etag=draft["etag"])
    assert response.status_code == 403
    assert response.json()["reason"] == "assessment_author_only"


def test_an_assessment_of_another_system_is_not_found(rw: RiskWorld) -> None:
    draft = _draft(rw)
    assert rw.create(system_id="other").status_code == 201
    wrong = f"{systems()}/other/assessments/{draft['assessment_id']}/versions/1"
    assert rw.get(VIEWER, wrong).status_code == 404
    assert rw.post(ADMIN, wrong + "/submit", etag=draft["etag"]).status_code == 404
    denied = [r for r in rw.records() if r.kind == "denied"]
    assert denied and denied[-1].denial is not None
    assert denied[-1].denial.code == "not_found"


def test_a_lost_submit_write_freezes_the_text_and_never_reuses_a_decided_review(
    rw: RiskWorld,
) -> None:
    draft = _draft(rw)
    original = rw.stores.assessments.replace
    calls = {"n": 0}

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise StaleVersionError("lost", reason="risk_document_modified")
        return await original(*args, **kwargs)

    rw.stores.assessments.replace = flaky  # type: ignore[method-assign]
    lost = rw.post(ADMIN, _version(draft) + "/submit", etag=draft["etag"])
    assert lost.status_code == 409
    item_id = review_item_id_for(rw.scope(ADMIN).customer_id, FINANCE, draft["assessment_id"], 1)
    _decide(rw, item_id, STEWARD, "approved")
    rewritten = [{"section_id": "intended-use", "narrative": "Rewritten.", "control_ids": []}]
    edited = rw.put(ADMIN, _version(draft), {"sections": rewritten}, etag=draft["etag"])
    assert edited.status_code == 409
    assert edited.json()["reason"] == "impact_assessment_review_exists"
    again = rw.post(ADMIN, _version(draft) + "/submit", etag=draft["etag"])
    assert again.status_code == 409
    assert again.json()["reason"] == "impact_assessment_review_exists"
    read = rw.get(VIEWER, _version(draft))
    assert read.status_code == 200 and read.json()["status"] == "draft"
