"""Shipped questionnaire and assessment templates (PRP-127 clarification 2).

Templates are YAML files under ``risk/templates/``, read once and validated here. They are the
product's own words; there is no template editor (NOT building). Questionnaire files are named
``questionnaire-*.yaml``, assessment templates ``assessment-*.yaml``.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Annotated, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

__all__ = [
    "TEMPLATE_DIR",
    "AssessmentSectionTemplate",
    "AssessmentTemplate",
    "Question",
    "QuestionnaireTemplate",
    "TemplateLoadError",
    "TemplateSet",
    "load_templates",
    "shipped_templates",
]

TEMPLATE_DIR: Final = Path(__file__).resolve().parent / "templates"
_SLUG = r"^[a-z0-9][a-z0-9._-]{0,63}$"
_VERSION = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$"
_QUESTION = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"


class TemplateLoadError(ValueError):
    """A shipped template file is invalid (names the file, never echoes its content)."""


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    question_id: Annotated[str, Field(pattern=_QUESTION)]
    topic: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    text: Annotated[str, Field(min_length=1, max_length=300)]
    required: bool = True


class QuestionnaireTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    template_id: Annotated[str, Field(pattern=_SLUG)]
    version: Annotated[str, Field(pattern=_VERSION)]
    framework: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    title: Annotated[str, Field(min_length=1, max_length=128)]
    questions: Annotated[tuple[Question, ...], Field(min_length=1, max_length=100)]

    @property
    def required_ids(self) -> frozenset[str]:
        return frozenset(q.question_id for q in self.questions if q.required)

    @property
    def question_ids(self) -> frozenset[str]:
        return frozenset(q.question_id for q in self.questions)


class AssessmentSectionTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    section_id: Annotated[str, Field(pattern=_QUESTION)]
    title: Annotated[str, Field(min_length=1, max_length=200)]


class AssessmentTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    template_id: Annotated[str, Field(pattern=_SLUG)]
    version: Annotated[str, Field(pattern=_VERSION)]
    title: Annotated[str, Field(min_length=1, max_length=128)]
    sections: Annotated[tuple[AssessmentSectionTemplate, ...], Field(min_length=1, max_length=50)]

    @property
    def section_ids(self) -> tuple[str, ...]:
        return tuple(s.section_id for s in self.sections)


class TemplateSet(BaseModel):
    model_config = ConfigDict(frozen=True)

    questionnaires: tuple[QuestionnaireTemplate, ...]
    assessments: tuple[AssessmentTemplate, ...]

    def questionnaire(self, template_id: str) -> QuestionnaireTemplate | None:
        return next((q for q in self.questionnaires if q.template_id == template_id), None)

    def assessment(self, template_id: str) -> AssessmentTemplate | None:
        return next((a for a in self.assessments if a.template_id == template_id), None)


def _read(path: Path) -> object:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise TemplateLoadError(f"{path.name}: not valid YAML") from exc


def load_templates(directory: Path = TEMPLATE_DIR) -> TemplateSet:
    """Load and validate every template under ``directory`` (ids must be unique per kind)."""
    questionnaires: list[QuestionnaireTemplate] = []
    assessments: list[AssessmentTemplate] = []
    for path in sorted(directory.glob("*.yaml")):
        data = _read(path)
        try:
            if path.name.startswith("questionnaire-"):
                questionnaires.append(QuestionnaireTemplate.model_validate(data))
            elif path.name.startswith("assessment-"):
                assessments.append(AssessmentTemplate.model_validate(data))
            else:
                raise TemplateLoadError(f"{path.name}: unknown template kind")
        except ValidationError as exc:
            raise TemplateLoadError(f"{path.name}: invalid template") from exc
    for kind, ids in (
        ("questionnaire", [q.template_id for q in questionnaires]),
        ("assessment", [a.template_id for a in assessments]),
    ):
        if len(ids) != len(set(ids)):
            raise TemplateLoadError(f"duplicate {kind} template id")
    for template in questionnaires:
        qids = [q.question_id for q in template.questions]
        if len(qids) != len(set(qids)):
            raise TemplateLoadError(f"{template.template_id}: duplicate question id")
    for assessment in assessments:
        sids = assessment.section_ids
        if len(sids) != len(set(sids)):
            raise TemplateLoadError(f"{assessment.template_id}: duplicate section id")
    return TemplateSet(questionnaires=tuple(questionnaires), assessments=tuple(assessments))


@functools.cache
def shipped_templates() -> TemplateSet:
    """The templates shipped with the product (read once per process)."""
    return load_templates()
