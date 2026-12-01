"""Response models of the undeclared-agents and completeness routes (PRP-76 item 4).

Class names are prefixed ``Undeclared`` / ``Completeness`` and stay stable because FastAPI publishes
them as ``openapi.json`` components. Nothing here claims an estate is complete or compliant: the
numbers describe metadata presence inside a bounded scan, nothing more.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

__all__ = [
    "CompletenessMetric",
    "CompletenessMetrics",
    "CompletenessResponse",
    "UndeclaredAgentView",
    "UndeclaredAgentsResponse",
]


class UndeclaredAgentView(BaseModel):
    """One telemetry-discovered draft agent a steward has not registered yet."""

    model_config = ConfigDict(extra="forbid")

    entity_id: StrictStr
    display_name: StrictStr
    domain_id: StrictStr
    discovery_rule: StrictStr | None = Field(
        default=None, description="The telemetry mapping rule that created the draft."
    )
    first_seen: StrictStr | None = Field(
        default=None, description="Oldest first_observed over the agent's edges; null with none."
    )
    last_seen: StrictStr | None = Field(
        default=None, description="Newest last_observed over the agent's edges; null with none."
    )
    etag: StrictStr = Field(description="The agent's ETag, for the edit form's If-Match.")
    version: StrictInt


class UndeclaredAgentsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UndeclaredAgentView]
    total: StrictInt = Field(description="Rows returned.")
    truncated: StrictBool = Field(
        description="The entity scan, the row cap or any edge scan stopped at its bound: partial."
    )
    scanned: StrictInt = Field(description="Draft agents examined.")
    max_scan_pages: StrictInt = Field(description="Page bound of every scan in this request.")


class CompletenessMetric(BaseModel):
    """One metric. ``unavailable`` (with ``reason``) when the contract lacks the field."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["available", "unavailable"]
    count: StrictInt | None = None
    ratio: float | None = Field(
        default=None, description="count / total; null when total is 0 or unavailable."
    )
    basis: StrictStr
    reason: StrictStr | None = Field(default=None, description="Reason code when unavailable.")


class CompletenessMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner: CompletenessMetric
    version_label: CompletenessMetric
    capability_tags: CompletenessMetric
    all_three: CompletenessMetric


class CompletenessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: StrictInt = Field(description="Active agents in the caller's scope that were scanned.")
    metrics: CompletenessMetrics
    ratio: float | None = Field(
        default=None,
        description=(
            "Share of scanned active agents with owner, version label and capability tags "
            "(same value as metrics.all_three.ratio); null when that metric is unavailable "
            "or there are no agents."
        ),
    )
    truncated: StrictBool = Field(description="Any scan stopped at its bound: counts are partial.")
    scanned: StrictInt = Field(description="Active agents examined.")
    max_scan_pages: StrictInt = Field(description="Page bound of every scan in this request.")
