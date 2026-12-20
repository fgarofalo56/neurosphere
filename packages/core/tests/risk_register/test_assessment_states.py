"""PRP-127 criteria 4 (state part) and 5: assessment drafts, submission, sealing, control ids."""

from __future__ import annotations

from datetime import timedelta

import pytest
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, StaleVersionError
from neurosphere_core.risk import (
    ASSESSMENT_REVIEW_ACTION_KIND,
    UNKNOWN_CONTROL_ID,
    AssessmentSectionInput,
    assessment_version_ref,
    review_item_id_for,
)
from neurosphere_core.risk.models import ASSESSMENT_REVIEW_EXISTS
from neurosphere_core.risk.service import AUTHOR_ONLY
from neurosphere_core.risk.store import SEALED

from .risk_world import (
    ADMIN,
    DOMAIN_A,
    NOW,
    STEWARD,
    STEWARD_2,
    VIEWER,
    actor,
    build_world,
    drafted,
    principal_id,
    sections,
)


async def _draft(world, scope=ADMIN):  # type: ignore[no-untyped-def]
    await drafted(world)
    return await world.service.create_assessment(
        scope, DOMAIN_A, "claims-triage", sections(), correlation_id="c"
    )


async def test_a_draft_follows_the_template_and_is_authored_by_the_caller() -> None:
    world = build_world()
    draft = await _draft(world)
    record = draft.assessment
    assert record.status == "draft" and record.version == 1
    assert record.authored_by.root == principal_id("a")
    assert record.sections[0].section_id == "intended-use"
    assert len(record.sections) == 7  # every template section, empty where not given
    assert record.approved_at is None and record.audit_id is None


async def test_an_unknown_control_id_is_refused_and_the_library_is_only_read() -> None:
    world = build_world()
    await drafted(world)
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.create_assessment(
            ADMIN,
            DOMAIN_A,
            "claims-triage",
            [AssessmentSectionInput("risks", "text", ("not-a-control",))],
            correlation_id="c",
        )
    assert caught.value.reason == UNKNOWN_CONTROL_ID


async def test_an_unknown_section_is_refused() -> None:
    world = build_world()
    await drafted(world)
    with pytest.raises(InvalidSchemaError):
        await world.service.create_assessment(
            ADMIN,
            DOMAIN_A,
            "claims-triage",
            [AssessmentSectionInput("made-up")],
            correlation_id="c",
        )


async def test_only_the_author_edits_or_submits() -> None:
    world = build_world()
    draft = await _draft(world)
    with pytest.raises(ForbiddenError) as caught:
        await world.service.save_draft(
            STEWARD,
            DOMAIN_A,
            draft.assessment.assessment_id.root,
            1,
            sections("x"),
            if_match=draft.etag,
            correlation_id="c",
        )
    assert caught.value.reason == AUTHOR_ONLY
    with pytest.raises(ForbiddenError):
        await world.service.submit(
            STEWARD,
            DOMAIN_A,
            draft.assessment.assessment_id.root,
            1,
            if_match=draft.etag,
            correlation_id="c",
        )


async def test_submit_opens_one_review_naming_the_version() -> None:
    world = build_world()
    draft = await _draft(world)
    aid = draft.assessment.assessment_id.root
    stored, item = await world.service.submit(
        ADMIN, DOMAIN_A, aid, 1, if_match=draft.etag, correlation_id="c"
    )
    assert stored.assessment.status == "in_review"
    assert stored.assessment.review_item_id == item.item_id
    assert item.kind == "recommendation"
    assert item.action_kind == ASSESSMENT_REVIEW_ACTION_KIND
    assert item.subject_ref == assessment_version_ref("commercial", "acme", aid, 1)
    assert item.maker_principal_id == principal_id("a")
    # A second submit of the same version is refused (not a second review).
    with pytest.raises(StaleVersionError):
        await world.service.submit(
            ADMIN, DOMAIN_A, aid, 1, if_match=stored.etag, correlation_id="c"
        )
    # In review: not editable.
    with pytest.raises(StaleVersionError):
        await world.service.save_draft(
            ADMIN, DOMAIN_A, aid, 1, sections("y"), if_match=stored.etag, correlation_id="c"
        )


async def test_a_submit_retry_after_a_lost_write_reuses_the_versions_own_item() -> None:
    world = build_world()
    draft = await _draft(world)
    aid = draft.assessment.assessment_id.root
    original = world.stores.assessments.replace
    calls = {"n": 0}

    async def flaky(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise StaleVersionError("lost", reason="risk_document_modified")
        return await original(*args, **kwargs)

    world.stores.assessments.replace = flaky  # type: ignore[method-assign]
    with pytest.raises(StaleVersionError):
        await world.service.submit(ADMIN, DOMAIN_A, aid, 1, if_match=draft.etag, correlation_id="c")
    stored, item = await world.service.submit(
        ADMIN, DOMAIN_A, aid, 1, if_match=draft.etag, correlation_id="c"
    )
    assert stored.assessment.status == "in_review" and item.maker_principal_id == principal_id("a")


async def test_a_lost_submit_write_never_seals_rewritten_text_with_an_earlier_approval() -> None:
    world = build_world()
    draft = await _draft(world)
    aid = draft.assessment.assessment_id.root
    original = world.stores.assessments.replace
    calls = {"n": 0}

    async def flaky(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise StaleVersionError("lost", reason="risk_document_modified")
        return await original(*args, **kwargs)

    world.stores.assessments.replace = flaky  # type: ignore[method-assign]
    # (1) The review item opens, then the document write is lost: still a draft.
    with pytest.raises(StaleVersionError):
        await world.service.submit(ADMIN, DOMAIN_A, aid, 1, if_match=draft.etag, correlation_id="c")
    item_id = review_item_id_for("acme", DOMAIN_A, aid, 1)
    # (2) A steward approves the open item.
    principal = STEWARD.to_contract().principal.principal_id
    await world.hitl.decide(
        item_id,
        str(getattr(principal, "root", principal)),
        actor(STEWARD),
        "approved",
        "ok",
        None,
        NOW + timedelta(minutes=5),
        "corr-decide",
        scope_hash=STEWARD.scope_hash,
    )
    # (3) The author may not change the text under the review item.
    with pytest.raises(StaleVersionError) as edited:
        await world.service.save_draft(
            ADMIN, DOMAIN_A, aid, 1, sections("rewritten"), if_match=draft.etag, correlation_id="c"
        )
    assert edited.value.reason == ASSESSMENT_REVIEW_EXISTS
    # (4) A resubmit does not reuse the decided item.
    with pytest.raises(StaleVersionError) as resubmitted:
        await world.service.submit(ADMIN, DOMAIN_A, aid, 1, if_match=draft.etag, correlation_id="c")
    assert resubmitted.value.reason == ASSESSMENT_REVIEW_EXISTS
    # (5) A read never seals it as approved, and the text is the submitted one.
    read = await world.service.get_assessment_version(VIEWER, DOMAIN_A, aid, 1, correlation_id="c")
    assert read.assessment.status == "draft"
    assert read.assessment.sections == draft.assessment.sections
    assert "rewritten" not in str(read.assessment.model_dump(mode="json"))


async def test_a_draft_with_an_open_review_item_is_frozen_but_resubmit_reuses_it() -> None:
    world = build_world()
    draft = await _draft(world)
    aid = draft.assessment.assessment_id.root
    original = world.stores.assessments.replace
    calls = {"n": 0}

    async def flaky(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise StaleVersionError("lost", reason="risk_document_modified")
        return await original(*args, **kwargs)

    world.stores.assessments.replace = flaky  # type: ignore[method-assign]
    with pytest.raises(StaleVersionError):
        await world.service.submit(ADMIN, DOMAIN_A, aid, 1, if_match=draft.etag, correlation_id="c")
    with pytest.raises(StaleVersionError) as edited:
        await world.service.save_draft(
            ADMIN, DOMAIN_A, aid, 1, sections("rewritten"), if_match=draft.etag, correlation_id="c"
        )
    assert edited.value.reason == ASSESSMENT_REVIEW_EXISTS
    stored, item = await world.service.submit(
        ADMIN, DOMAIN_A, aid, 1, if_match=draft.etag, correlation_id="c"
    )
    assert stored.assessment.status == "in_review" and item.state_name == "pending"
    assert stored.assessment.sections == draft.assessment.sections


async def test_an_approved_version_is_sealed_in_the_store() -> None:
    world = build_world()
    draft = await _draft(world)
    record = draft.assessment.model_copy(update={"status": "approved"})
    # Force an approved document to exercise the store's seal directly.
    approved_doc = await world.stores.assessments.replace(
        record.model_validate(
            {
                **record.model_dump(mode="json"),
                "review_item_id": "item-1",
                "approved_at": "2026-12-01T12:00:00Z",
                "audit_id": "00000000-0000-4000-8000-000000000001",
            }
        ),
        if_match=draft.etag,
    )
    edited = approved_doc.assessment.model_validate(
        {
            **approved_doc.assessment.model_dump(mode="json"),
            "sections": [
                {
                    "section_id": "intended-use",
                    "title": "T",
                    "narrative": "edited",
                    "control_ids": [],
                }
            ],
        }
    )
    with pytest.raises(StaleVersionError) as caught:
        await world.stores.assessments.replace(edited, if_match=approved_doc.etag)
    assert caught.value.reason == SEALED


async def test_draft_edits_need_the_current_etag() -> None:
    world = build_world()
    draft = await _draft(world)
    aid = draft.assessment.assessment_id.root
    saved = await world.service.save_draft(
        ADMIN, DOMAIN_A, aid, 1, sections("second"), if_match=draft.etag, correlation_id="c"
    )
    assert saved.assessment.sections[0].narrative == "second"
    with pytest.raises(StaleVersionError):
        await world.service.save_draft(
            ADMIN, DOMAIN_A, aid, 1, sections("third"), if_match=draft.etag, correlation_id="c"
        )
    assert "second" not in world.audit_text()


async def test_a_steward_can_author_too() -> None:
    world = build_world()
    draft = await _draft(world, STEWARD_2)
    assert draft.assessment.authored_by.root == principal_id("c")
