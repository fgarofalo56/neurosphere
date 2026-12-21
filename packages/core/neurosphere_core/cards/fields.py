"""Closed field catalogues of the agent and model cards (PRP-131 item 3).

A card has one row per catalogued field. A field names its source kind up front; its value is
filled from recorded facts or the row says ``not_recorded``. Nothing in this module is free text a
person typed: labels are fixed UI strings, and the two customer-authored fields (a description and
an intended use) are listed in :data:`CUSTOMER_AUTHORED` so every rendering can say so.

Wording rule: a card lists recorded facts and states no verdict. The only sentence that names
safety, compliance or certification is :data:`DISCLAIMER`, which denies the claim. Test
``test_no_verdict_words`` walks every rendered string for the banned words.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "AGENT_FIELDS",
    "CARD_TEMPLATE_VERSION",
    "CUSTOMER_AUTHORED",
    "DISCLAIMER",
    "EVALUATION_DIMENSIONS",
    "MODEL_FIELDS",
    "SCOPE_LIMITED",
    "FieldSpec",
    "SourceKind",
    "fields_for",
]

CARD_TEMPLATE_VERSION: Final = "1"
DISCLAIMER: Final = (
    "This card lists recorded facts. NeuroSphere does not assess, certify or guarantee safety, "
    "compliance or fitness for use."
)
#: Reason code on ``scope_note`` when a source the reader may not read was left out.
SCOPE_LIMITED: Final = "source_scope_limited"
SourceKind = Literal["catalog", "evaluation", "safety_evaluation", "policy", "risk"]
EVALUATION_DIMENSIONS: Final = (
    "task_success",
    "groundedness",
    "safety",
    "tool_correctness",
    "user_feedback",
    "drift",
)
#: Fields whose value is text the customer wrote (shown as such on the page and in the export).
CUSTOMER_AUTHORED: Final = frozenset({"description", "intended_use"})


@dataclass(frozen=True, slots=True)
class FieldSpec:
    field_id: str
    label: str
    source: SourceKind


_EVALUATION = tuple(
    FieldSpec(f"eval_{d}", f"Evaluation: {d.replace('_', ' ')}", "evaluation")
    for d in EVALUATION_DIMENSIONS
)
_COMMON_TAIL = (
    FieldSpec("risk_tier", "Risk tier as recorded", "risk"),
    FieldSpec("impact_assessment", "Impact assessment as recorded", "risk"),
    *_EVALUATION,
    FieldSpec("safety_evaluation", "Latest safety evaluation record", "safety_evaluation"),
    FieldSpec("open_policy_violations", "Open policy violations", "policy"),
)

AGENT_FIELDS: Final = (
    FieldSpec("agent", "Agent", "catalog"),
    FieldSpec("current_version", "Current version of the agent", "catalog"),
    FieldSpec("description", "Description", "catalog"),
    FieldSpec("version_label", "Version label", "catalog"),
    FieldSpec("semver", "Semantic version", "catalog"),
    FieldSpec("released_at", "Released", "catalog"),
    FieldSpec("lifecycle_status", "Lifecycle status", "catalog"),
    FieldSpec("owner", "Owners", "catalog"),
    FieldSpec("models", "Model deployments used", "catalog"),
    FieldSpec("tools", "Tools invoked", "catalog"),
    FieldSpec("data_sources", "Data sources read or grounded on", "catalog"),
    FieldSpec("approval", "Approval state", "catalog"),
    FieldSpec("intended_use", "Intended use", "risk"),
    *_COMMON_TAIL,
)
MODEL_FIELDS: Final = (
    FieldSpec("deployment_name", "Deployment name", "catalog"),
    FieldSpec("model_name", "Model name", "catalog"),
    FieldSpec("model_version", "Model version", "catalog"),
    FieldSpec("provider", "Provider", "catalog"),
    FieldSpec("region", "Region", "catalog"),
    FieldSpec("sku", "SKU", "catalog"),
    FieldSpec("modalities", "Modalities", "catalog"),
    FieldSpec("context_window_tokens", "Context window (tokens)", "catalog"),
    FieldSpec("max_output_tokens", "Maximum output (tokens)", "catalog"),
    FieldSpec("supports_tool_calling", "Tool calling", "catalog"),
    FieldSpec("lifecycle_status", "Lifecycle status", "catalog"),
    FieldSpec("owner", "Owners", "catalog"),
    FieldSpec("used_by", "Agent versions using this deployment", "catalog"),
    FieldSpec("intended_use", "Intended use", "risk"),
    *_COMMON_TAIL,
)


def fields_for(card_kind: Literal["agent_card", "model_card"]) -> tuple[FieldSpec, ...]:
    return AGENT_FIELDS if card_kind == "agent_card" else MODEL_FIELDS
