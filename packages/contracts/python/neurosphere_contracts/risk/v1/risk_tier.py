# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from ...admin.v1 import common as common_1
from ...catalog.v1 import common


class QuestionnaireAnswer(BaseModel):
    """
    One questionnaire answer.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    question_id: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
    answer: Literal["yes", "no", "unknown", "not_applicable"]
    note: Annotated[StrictStr | None, Field(max_length=500)] = ""
    """
    Optional customer note, at most 500 characters.
    """


class RiskTierDetermination(BaseModel):
    """
    The customer's recorded risk-tier determination for one AI system, with the questionnaire it was made from as evidence (PRP-110, owner decision GD-15). The tier is the customer's own recorded determination: the product never states a legal classification, and no field here is a verdict. determined_by, questionnaire_id and questionnaire_version are required so every determination names who made it and from which questionnaire. The framework tier tokens are placeholders to be verified by PRP-128 against the official sources; they are not authoritative.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    determination_id: common_1.Slug
    ai_system_id: common_1.Slug
    framework: Literal["eu_ai_act", "nist_ai_rmf", "iso_42001", "internal"]
    """
    Framework the customer used for the determination. Open-ended: readers must tolerate unknown values.
    """
    tier: Literal["prohibited", "high", "limited", "minimal", "not_determined"]
    """
    Tier the customer recorded. Open-ended: readers must tolerate unknown values. These tokens are placeholders to be verified by PRP-128 against the official sources, not authoritative, and are never a legal classification made by the product.
    """
    questionnaire_id: common_1.Slug
    """
    Questionnaire the answers belong to.
    """
    questionnaire_version: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")]
    """
    Version of that questionnaire.
    """
    answers: Annotated[list[QuestionnaireAnswer], Field(max_length=100)]
    """
    The customer's answers, at most 100; at least one unless the tier is not_determined.
    """
    determined_by: common_1.PersonId
    """
    Pseudonymous person id of the person who made the determination.
    """
    determined_at: common.Timestamp
    review_item_id: Annotated[StrictStr | None, Field(pattern="^[A-Za-z0-9._-]{1,128}$")] = None
    """
    Review item that approved the determination; null when none.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
