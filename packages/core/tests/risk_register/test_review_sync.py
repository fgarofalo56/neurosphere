"""PRP-127 criterion 4: the outcome is applied once, never by the author or a foreign item."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from neurosphere_core.errors import ForbiddenError
from neurosphere_core.risk import review_item_id_for
from neurosphere_core.risk.models import StoredAssessment
from neurosphere_core.scope import IdentityScope

from .risk_world import (
    ADMIN,
    DOMAIN_A,
    NOW,
    STEWARD,
    VIEWER,
    World,
    actor,
    build_world,
    drafted,
    principal_id,
    sections,
)


async def _submitted(world: World) -> StoredAssessment:
    await drafted(world)
    draft = await world.service.create_assessment(
        ADMIN, DOMAIN_A, "claims-triage", sections(), correlation_id="c"
    )
    stored, _ = await world.service.submit(
        ADMIN,
        DOMAIN_A,
        draft.assessment.assessment_id.root,
        1,
        if_match=draft.etag,
        correlation_id="c",
    )
    return stored


async def _decide(
    world: World, stored: StoredAssessment, scope: IdentityScope, decision: str, reason: str = "ok"
) -> None:
    principal = scope.to_contract().principal.principal_id
    await world.hitl.decide(
        stored.assessment.review_item_id or "",
        str(getattr(principal, "root", principal)),
        actor(scope),
        decision,  # type: ignore[arg-type]
        reason,
        None,
        NOW + timedelta(minutes=5),
        "corr-decide",
        scope_hash=scope.scope_hash,
    )


async def _read(world: World, stored: StoredAssessment, version: int = 1) -> StoredAssessment:
    return await world.service.get_assessment_version(
        VIEWER, DOMAIN_A, stored.assessment.assessment_id.root, version, correlation_id="c"
    )


async def test_the_author_cannot_decide_their_own_assessment() -> None:
    world = build_world()
    stored = await _submitted(world)
    with pytest.raises(ForbiddenError) as caught:
        await _decide(world, stored, ADMIN, "approved")
    assert caught.value.reason == "self_approval_forbidden"
    assert (await _read(world, stored)).assessment.status == "in_review"


async def test_an_approval_by_a_curator_seals_the_version() -> None:
    world = build_world()
    stored = await _submitted(world)
    await _decide(world, stored, STEWARD, "approved")
    read = await _read(world, stored)
    record = read.assessment
    assert record.status == "approved"
    assert record.approved_at is not None and record.audit_id is not None
    assert read.decided_by == principal_id("b")
    applied = [
        r for r in world.audit_records() if r["operation"] == "risk.assessment_review_applied"
    ]
    assert applied and all(
        r["actor"]["principal_pseudonym"] == "svc.neurosphere-risk" for r in applied
    )
    # A second read applies nothing more (idempotent).
    count = len(world.audit_records())
    await _read(world, stored)
    assert len(world.audit_records()) == count


async def test_a_change_after_approval_creates_the_next_version_and_supersedes_on_approval() -> (
    None
):
    world = build_world()
    stored = await _submitted(world)
    await _decide(world, stored, STEWARD, "approved")
    approved = await _read(world, stored)
    aid = approved.assessment.assessment_id.root
    following = await world.service.save_draft(
        ADMIN, DOMAIN_A, aid, 2, sections("revised"), if_match=approved.etag, correlation_id="c"
    )
    assert following.assessment.version == 2 and following.assessment.status == "draft"
    v2, _ = await world.service.submit(
        ADMIN, DOMAIN_A, aid, 2, if_match=following.etag, correlation_id="c"
    )
    await _decide(world, v2, STEWARD, "approved")
    assert (await _read(world, stored, 2)).assessment.status == "approved"
    v1 = await _read(world, stored, 1)
    assert v1.assessment.status == "superseded"
    assert v1.assessment.sections == approved.assessment.sections  # sealed content kept


async def test_a_rejection_returns_the_version_with_the_reviewers_reason() -> None:
    world = build_world()
    stored = await _submitted(world)
    await _decide(world, stored, STEWARD, "rejected", "Section 3 needs the data owners")
    read = await _read(world, stored)
    assert read.assessment.status == "rejected"
    assert read.review_reason == "Section 3 needs the data owners"
    risk_records = [r for r in world.audit_records() if r["operation"].startswith("risk.")]
    assert "Section 3 needs the data owners" not in json.dumps(risk_records)


async def test_a_foreign_item_never_seals_a_version() -> None:
    world = build_world()
    stored = await _submitted(world)
    # Another version's review approved by a curator: point this version at it.
    other_id = review_item_id_for("acme", DOMAIN_A, "ia-other", 1)
    await world.hitl.open_item(
        kind="recommendation",
        action_kind="impact_assessment_review",
        customer_id="acme",
        domain_id=DOMAIN_A,
        subject_ref="commercial:acme:neurosphere:impact_assessment:ia-other/v1",
        now=NOW,
        correlation_id="corr-x",
        item_id=other_id,
        maker_principal_id=principal_id("a"),
    )
    forged = stored.assessment.model_copy(update={"review_item_id": other_id})
    hijacked = await world.stores.assessments.replace(forged, if_match=stored.etag)
    principal = STEWARD.to_contract().principal.principal_id
    await world.hitl.decide(
        other_id,
        str(getattr(principal, "root", principal)),
        actor(STEWARD),
        "approved",
        "ok",
        None,
        NOW + timedelta(minutes=5),
        "corr-d",
        scope_hash=STEWARD.scope_hash,
    )
    result = await world.service.sync_assessment_review(hijacked, correlation_id="c")
    assert result.outcome == "foreign"
    assert (await _read(world, stored)).assessment.status == "in_review"


async def test_an_approval_naming_the_author_as_reviewer_is_refused_on_read_back() -> None:
    world = build_world()
    stored = await _submitted(world)
    await _decide(world, stored, STEWARD, "approved")

    # Simulate a decision record whose reviewer is the author (e.g. a policy override).
    async def decisions(item_id: str):  # type: ignore[no-untyped-def]
        real = await type(world.hitl).decisions(world.hitl, item_id)
        return [d.model_copy(update={"reviewer": actor(ADMIN)}) for d in real]

    world.hitl.decisions = decisions  # type: ignore[method-assign]
    result = await world.service.sync_assessment_review(stored, correlation_id="c")
    assert result.outcome == "self_approval_refused"
    read = await world.stores.assessments.get(
        "acme", DOMAIN_A, stored.assessment.assessment_id.root, 1
    )
    assert read is not None and read.assessment.status == "rejected"
    assert read.review_reason == "self_approval_refused"


async def test_an_expired_review_returns_the_version() -> None:
    world = build_world()
    stored = await _submitted(world)
    item = await world.hitl.get(stored.assessment.review_item_id or "")
    assert item is not None
    await world.hitl.apply_timers(item, NOW + timedelta(days=8), correlation_id="corr-e")
    read = await _read(world, stored)
    assert read.assessment.status == "rejected" and read.review_reason == "review_expired"
