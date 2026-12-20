"""PRP-127 clarification 2: the shipped templates load, and their wording makes no claim."""

from __future__ import annotations

from pathlib import Path

import pytest
from neurosphere_core.compliance.claims import scan_for_claims
from neurosphere_core.risk.template_loader import (
    TEMPLATE_DIR,
    TemplateLoadError,
    load_templates,
    shipped_templates,
)


def test_the_shipped_templates_load() -> None:
    templates = shipped_templates()
    questionnaire = templates.questionnaire("ai-use-v1")
    assert questionnaire is not None and questionnaire.version == "1"
    assert questionnaire.framework == "internal"
    topics = {q.topic for q in questionnaire.questions}
    assert topics == {
        "purpose",
        "affected_people",
        "autonomy",
        "human_oversight",
        "data_sensitivity",
        "external_exposure",
    }
    assessment = templates.assessment("impact-v1")
    assert assessment is not None and "intended-use" in assessment.section_ids


def test_template_text_states_no_classification() -> None:
    for path in TEMPLATE_DIR.glob("*.yaml"):
        text = path.read_text(encoding="utf-8")
        assert scan_for_claims(text) == [], path.name
        lowered = text.lower()
        for phrase in ("is high-risk", "classified as", "compliant", "certified"):
            assert phrase not in lowered, (path.name, phrase)


def test_a_bad_template_is_refused(tmp_path: Path) -> None:
    (tmp_path / "questionnaire-bad.yaml").write_text("template_id: Bad Id\n", encoding="utf-8")
    with pytest.raises(TemplateLoadError):
        load_templates(tmp_path)


def test_duplicate_question_ids_are_refused(tmp_path: Path) -> None:
    (tmp_path / "questionnaire-dup.yaml").write_text(
        "template_id: dup\nversion: '1'\nframework: internal\ntitle: Dup\nquestions:\n"
        "  - {question_id: q1, topic: purpose, text: One}\n"
        "  - {question_id: q1, topic: purpose, text: Two}\n",
        encoding="utf-8",
    )
    with pytest.raises(TemplateLoadError):
        load_templates(tmp_path)
