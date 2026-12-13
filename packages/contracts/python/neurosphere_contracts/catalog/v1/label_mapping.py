# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from . import common


class LabelMappingEntry(BaseModel):
    """
    Maps one source label to NeuroSphere sensitivity categories and, optionally, a classification.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    label_kind: Literal["sensitivity_label", "classification", "tag"]
    label_id: Annotated[StrictStr, Field(max_length=256, min_length=1)]
    sensitivity_categories: Annotated[
        list[common.SensitivityCategory], Field(max_length=10, min_length=1)
    ]
    classification: common.Classification | None = None
    """
    Classification the label implies; null leaves the classification unchanged.
    """


class LabelMapping(BaseModel):
    """
    Operator configuration that maps the labels of one customer catalog system (Microsoft Purview, Databricks Unity Catalog or manual) onto NeuroSphere sensitivity categories and classification; the body of admin_kind label_mapping (PRP-110; core refuses the kind until PRP-120 registers it). A mapping only translates label identifiers; it never copies asset content. Precedence (owner decision GD-11): a steward-curated, locked value wins over a customer label mapped here, and a mapped customer label wins over a NeuroSphere inference; PRP-120 implements the rule.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    mapping_id: Annotated[StrictStr, Field(pattern="^[a-z0-9][a-z0-9._-]{0,63}$")]
    """
    Lowercase operator-chosen identifier, unique per customer.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    system: Literal["purview", "unity_catalog", "manual"]
    """
    Customer catalog the labels come from. Open-ended: readers must tolerate unknown values.
    """
    entries: Annotated[list[LabelMappingEntry], Field(max_length=512)]
    """
    One entry per source label; at most 512.
    """
    version: Annotated[StrictInt, Field(ge=1)]
    """
    Version of this mapping document, incremented on every accepted write.
    """
