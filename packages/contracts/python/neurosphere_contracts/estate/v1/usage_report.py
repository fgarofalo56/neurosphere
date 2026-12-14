# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
)

from ...admin.v1 import common as common_1
from ...catalog.v1 import common


class UsageMetric(BaseModel):
    """
    One aggregate figure. Unknown is null, never 0.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    metric: Literal[
        "seats_assigned",
        "seats_active",
        "active_users",
        "interactions",
        "suggestions_shown",
        "suggestions_accepted",
        "lines_accepted",
        "agents_published",
        "cost",
        "sign_ins",
        "consent_grants_admin",
        "consent_grants_user",
        "tokens",
    ]
    """
    Open-ended: readers must tolerate unknown values.
    """
    feature: Annotated[StrictStr | None, Field(pattern="^[a-z0-9][a-z0-9._-]{0,63}$")] = None
    """
    Vendor feature the figure belongs to, as a lowercase token; null for the whole product.
    """
    value: Annotated[StrictFloat | None, Field(ge=0.0)]
    """
    Figure as reported, or null when unknown. Never 0 for unknown.
    """
    unit: Literal["count", "currency", "tokens"]
    currency: Annotated[StrictStr | None, Field(pattern="^[A-Z]{3}$")] = None
    """
    ISO 4217 code when the unit is currency and a value is present; null for every other unit.
    """
    suppressed_below: Annotated[StrictInt | None, Field(ge=2, le=1000)] = None
    """
    Set when the vendor withholds a figure for privacy: the figure exists but is smaller than this number (2 to 1000), so value is null. Unknown stays null in both fields: a null value with a null suppressed_below means the vendor did not report it.
    """


class UsageReport(BaseModel):
    """
    Aggregate usage of one SaaS or developer AI assistant over one reporting period, as the vendor declares it (PRP-110; written by the estate connectors PRP-122 to PRP-126). Only aggregates are stored: no per-user rows, no prompts, no completions. A metric value is a number >= 0, or null when the vendor did not report it: unknown is null, never 0. Granularity is whatever the vendor declares and is never re-bucketed here.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    report_id: common_1.Slug
    """
    Report identifier, unique per customer.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    source_system: Literal[
        "m365_copilot",
        "copilot_studio",
        "github_copilot",
        "cursor",
        "openai_enterprise",
        "anthropic_claude",
        "claude_code",
        "other",
    ]
    """
    Assistant the report describes. Open-ended: readers must tolerate unknown values. Connector build order is decided by the connector PRPs, not by this list.
    """
    connector_id: common_1.Slug
    """
    Connector that collected the report.
    """
    period_start: common.Timestamp
    period_end: common.Timestamp
    granularity: Literal["day", "week", "month", "period_total"]
    """
    Bucket size as declared by the vendor.
    """
    metrics: Annotated[list[UsageMetric], Field(max_length=64)]
    """
    Aggregate metrics; at most 64.
    """
    per_user_available: StrictBool
    """
    True when the vendor can report per-user figures. Aggregates only are stored whatever this says.
    """
    collected_at: common.Timestamp
