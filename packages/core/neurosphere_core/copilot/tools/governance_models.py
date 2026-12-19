"""Argument and result models of the governance tools (PRP-116 item 1).

Arguments are typed filters only (no free text, no scope, domain or customer field). Results are
explicit allowlists: every row model lists its fields, forbids extra keys, and is checked by a
schema walk (:func:`content_shaped_fields`) that refuses any field named like captured content.
``search_interactions`` projects each interaction record through :data:`INTERACTION_TOOL_FIELDS`:
never ``content_ref``, a principal pseudonym, a finding offset or any text of the interaction.

Explanations are fixed server-side templates per rule kind (:data:`EXPLANATION_TEMPLATES`): no
model-written rule text and no legal or compliance verdict.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import datetime
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from neurosphere_core.copilot.tools.args import ToolArgs

__all__ = [
    "CONTENT_FIELD_NAMES",
    "CONTENT_FIELD_SUFFIXES",
    "EXPLANATION_TEMPLATES",
    "INTERACTION_TOOL_FIELDS",
    "MAX_INTERACTION_ROWS",
    "MAX_INTERACTION_WINDOW_DAYS",
    "DraftEnforcementModeChangeArgs",
    "EvidenceRefRow",
    "ExceptionRequestRow",
    "FindingRow",
    "InteractionPartRow",
    "InteractionRow",
    "ListPoliciesArgs",
    "ListViolationsArgs",
    "ModeChangeDraftRow",
    "PolicyRow",
    "RequestPolicyExceptionArgs",
    "SearchInteractionsArgs",
    "TrailRow",
    "TrailStepRow",
    "ViolationExplanationRow",
    "ViolationRefArgs",
    "ViolationRow",
    "content_shaped_fields",
    "explanation_for",
]

#: Rows per ``search_interactions`` call (server ceiling).
MAX_INTERACTION_ROWS: Final = 50
#: Widest ``search_interactions`` window.
MAX_INTERACTION_WINDOW_DAYS: Final = 30

_UUID: Final = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
_SLUG: Final = r"^[a-z0-9][a-z0-9._-]{0,127}$"
_CODE: Final = r"^[a-z][a-z0-9_]{0,63}$"
_REF: Final = r"^[A-Za-z0-9._:/=-]{1,512}$"


RuleKind = Literal[
    "model_allow_list",
    "data_sensitivity_access",
    "residency",
    "budget",
    "required_owner",
    "required_attestation",
    "required_approval",
    "content_rule",
    "registration_required",
    "identity_entitlement",
]
Severity = Literal["low", "medium", "high", "critical"]

# -- arguments -----------------------------------------------------------------------------------


class _Limited(ToolArgs):
    limit: Annotated[int, Field(ge=1, le=1000)] = 20
    """Rows wanted; the server clamps it (100 for policies and violations, 50 for interactions)."""


class ListPoliciesArgs(_Limited):
    status: Literal["draft", "published", "retired"] | None = None
    policy_id: Annotated[StrictStr, Field(pattern=_SLUG)] | None = None


class ListViolationsArgs(_Limited):
    status: Literal["open", "excepted", "resolved", "superseded"] | None = None
    severity: Severity | None = None
    rule_kind: RuleKind | None = None
    policy_id: Annotated[StrictStr, Field(pattern=_SLUG)] | None = None


class ViolationRefArgs(ToolArgs):
    violation_id: Annotated[StrictStr, Field(pattern=_UUID)]


class SearchInteractionsArgs(_Limited):
    """Metadata filters. ``since``/``until`` default to the last day; the window is at most 30
    days. There is no principal filter and no text search."""

    agent_id: Annotated[StrictStr, Field(pattern=_REF)] | None = None
    tool_id: Annotated[StrictStr, Field(pattern=_REF)] | None = None
    data_asset_id: Annotated[StrictStr, Field(pattern=_REF)] | None = None
    detected_category: Annotated[StrictStr, Field(pattern=_CODE)] | None = None
    since: datetime | None = None
    until: datetime | None = None


class RequestPolicyExceptionArgs(ToolArgs):
    violation_id: Annotated[StrictStr, Field(pattern=_UUID)]
    reason_code: Annotated[StrictStr, Field(pattern=_CODE)]
    expiry_days: Annotated[int, Field(ge=1, le=365)]


class DraftEnforcementModeChangeArgs(ToolArgs):
    binding_id: Annotated[StrictStr, Field(pattern=_SLUG)]
    mode: Literal["off", "audit", "enforce"]


# -- result rows ---------------------------------------------------------------------------------


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SubjectRow(_Row):
    canonical_id: str
    entity_type: str


class PolicyRow(_Row):
    policy_id: str
    policy_version: int
    domain_id: str
    display_name: str
    status: str
    mode: str | None
    severity: str
    rule_ids: list[str]
    rule_kinds: list[str]
    published_at: str | None


class ViolationRow(_Row):
    violation_id: str
    domain_id: str
    policy_id: str
    policy_version: int
    rule_id: str
    rule_kind: str
    severity: str
    status: str
    subject: SubjectRow
    first_seen_at: str
    last_seen_at: str
    occurrence_count: int
    evidence_count: int
    exception_id: str | None


class EvidenceRefRow(_Row):
    """A reference (kind and id). An ``interaction_record`` ref is an id, never resolved."""

    evidence_kind: str
    ref: str
    observed_at: str


class ViolationExplanationRow(_Row):
    violation_id: str
    domain_id: str
    policy_id: str
    policy_version: int
    rule_id: str
    rule_kind: str
    rule_params: dict[str, Any] | None
    """The matched rule's declarative parameters (``None`` when that version is not readable)."""
    severity: str
    status: str
    subject: SubjectRow
    evidence: list[EvidenceRefRow]
    first_seen_at: str
    last_seen_at: str
    occurrence_count: int
    exception_id: str | None
    exception_status: Literal["none", "exception_on_record", "excepted"]
    explanation: str
    """Fixed server template for the rule kind (:data:`EXPLANATION_TEMPLATES`)."""


class InteractionPartRow(_Row):
    part: str
    char_count: int


class FindingRow(_Row):
    category: str
    count: int
    action: str


class InteractionRow(_Row):
    """Interaction METADATA (GD-3). The field list is :data:`INTERACTION_TOOL_FIELDS`."""

    interaction_id: str
    domain_id: str
    occurred_at: str
    agent_id: str | None
    agent_version_id: str | None
    tool_id: str | None
    service_id: str | None
    mcp_server_id: str | None
    capture_source: str
    redaction_state: str
    part_kinds: list[InteractionPartRow]
    findings_summary: list[FindingRow]
    sensitivity_categories: list[str]
    data_asset_ids: list[str]
    retention_class: str | None
    on_hold: bool


#: The only interaction fields a tool returns (a test pins it to ``InteractionRow``).
INTERACTION_TOOL_FIELDS: Final = (
    "interaction_id",
    "domain_id",
    "occurred_at",
    "agent_id",
    "agent_version_id",
    "tool_id",
    "service_id",
    "mcp_server_id",
    "capture_source",
    "redaction_state",
    "part_kinds",
    "findings_summary",
    "sensitivity_categories",
    "data_asset_ids",
    "retention_class",
    "on_hold",
)


class TrailStepRow(_Row):
    step: str
    status: str
    at: str | None
    audit_ids: list[str]
    refs: list[str]


class TrailRow(_Row):
    violation_id: str
    domain_id: str
    steps: list[TrailStepRow]
    complete: bool
    chain_verified: bool
    truncated: bool


class ExceptionRequestRow(_Row):
    exception_id: str
    violation_id: str
    domain_id: str
    review_item_id: str
    status: Literal["requested"]
    expires_at: str
    next_step: Literal["decide_in_review_queue"] = "decide_in_review_queue"


class ModeChangeDraftRow(_Row):
    intent_id: str
    domain_id: str
    state: str
    action_kind: str
    binding_id: str
    point: str
    current_mode: str
    proposed_mode: str
    target_version: str
    next_step: Literal["confirm_in_ui"] = "confirm_in_ui"


# -- explanation templates -----------------------------------------------------------------------

EXPLANATION_TEMPLATES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "model_allow_list": (
            "The subject used a model or deployment that is not on the rule's allow list."
        ),
        "data_sensitivity_access": (
            "The subject accessed data in a sensitivity category the rule restricts, without "
            "the condition the rule requires."
        ),
        "residency": "The subject ran in a geography or region the rule does not allow.",
        "budget": "Spend crossed the rule's threshold of the referenced budget.",
        "required_owner": "The subject has fewer active owners than the rule requires.",
        "required_attestation": "The subject lacks a current attestation of the required kind.",
        "required_approval": "The subject is active without the approval the rule requires.",
        "content_rule": (
            "Captured interactions of the subject had detected categories the rule restricts, "
            "at least the rule's minimum count within its window. Only category counts are "
            "recorded here; the interaction content is not available to this tool."
        ),
        "registration_required": (
            "The subject was observed without a registration after the rule's grace period."
        ),
        "identity_entitlement": (
            "The subject's identity holds an entitlement the rule restricts, without the "
            "condition the rule requires."
        ),
    }
)
_UNKNOWN_KIND: Final = "The rule kind is not known to this server; see the rule parameters."


def explanation_for(rule_kind: str) -> str:
    return EXPLANATION_TEMPLATES.get(rule_kind, _UNKNOWN_KIND)


# -- the content-shaped name walk ----------------------------------------------------------------

#: Field names that would carry captured content (GD-3); refused anywhere in a result schema.
CONTENT_FIELD_NAMES: Final = frozenset(
    {"text", "content", "content_ref", "prompt", "response", "messages", "body"}
)
CONTENT_FIELD_SUFFIXES: Final = ("prompt", "response")


def _walk(node: Any, path: str) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():  # pyright: ignore[reportUnknownVariableType]
            if key == "properties" and isinstance(value, dict):
                for name, sub in value.items():  # pyright: ignore[reportUnknownVariableType]
                    field = str(name)  # pyright: ignore[reportUnknownArgumentType]
                    where = f"{path}.{field}" if path else field
                    if field in CONTENT_FIELD_NAMES or field.endswith(CONTENT_FIELD_SUFFIXES):
                        yield where
                    if where.endswith("parts.text"):
                        yield where
                    yield from _walk(sub, where)
            else:
                yield from _walk(value, path)
    elif isinstance(node, list):
        for item in node:  # pyright: ignore[reportUnknownVariableType]
            yield from _walk(item, path)


def content_shaped_fields(schema: Mapping[str, Any]) -> list[str]:
    """Dotted paths of every content-shaped property in a JSON schema (``$defs`` included)."""
    return sorted(set(_walk(dict(schema), "")))
