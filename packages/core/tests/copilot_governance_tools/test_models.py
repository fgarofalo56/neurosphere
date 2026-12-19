"""PRP-116 criterion 4 (static half): the governance tool models are content-free allowlists."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_core.copilot.tools import governance_models as gm
from neurosphere_core.copilot.tools.registry import SCOPE_SHAPED_KEYS
from neurosphere_core.governance.policy import RULE_KINDS
from pydantic import BaseModel

ROW_MODELS: tuple[type[BaseModel], ...] = (
    gm.PolicyRow,
    gm.ViolationRow,
    gm.ViolationExplanationRow,
    gm.InteractionRow,
    gm.TrailRow,
    gm.ExceptionRequestRow,
    gm.ModeChangeDraftRow,
)
ARG_MODELS: tuple[type[BaseModel], ...] = (
    gm.ListPoliciesArgs,
    gm.ListViolationsArgs,
    gm.ViolationRefArgs,
    gm.SearchInteractionsArgs,
    gm.RequestPolicyExceptionArgs,
    gm.DraftEnforcementModeChangeArgs,
)


@pytest.mark.parametrize("model", ROW_MODELS, ids=lambda m: m.__name__)
def test_no_result_model_has_a_content_shaped_field(model: type[BaseModel]) -> None:
    assert gm.content_shaped_fields(model.model_json_schema()) == []
    assert model.model_config.get("extra") == "forbid"


@pytest.mark.parametrize("model", ARG_MODELS, ids=lambda m: m.__name__)
def test_arguments_carry_no_scope_or_free_text(model: type[BaseModel]) -> None:
    schema = model.model_json_schema()
    assert gm.content_shaped_fields(schema) == []
    for name in model.model_fields:
        normalized = name.replace("_", "").lower()
        assert normalized not in SCOPE_SHAPED_KEYS, name
        assert name not in {"query", "q", "search", "principal_id", "interaction_id"}, name


def test_the_walk_flags_every_content_shape() -> None:
    schema: dict[str, Any] = {
        "properties": {
            "text": {},
            "content_ref": {},
            "body": {},
            "messages": {},
            "user_prompt": {},
            "model_response": {},
            "parts": {"properties": {"text": {}}},
            "ok": {"properties": {"content": {}}},
        },
        "$defs": {"X": {"properties": {"prompt": {}}}},
    }
    found = gm.content_shaped_fields(schema)
    for path in (
        "text",
        "content_ref",
        "body",
        "messages",
        "user_prompt",
        "model_response",
        "parts.text",
        "ok.content",
        "prompt",
    ):
        assert path in found, path


def test_interaction_allowlist_is_the_row_and_a_strict_subset_of_the_record() -> None:
    assert tuple(gm.InteractionRow.model_fields) == gm.INTERACTION_TOOL_FIELDS
    record_fields = set(InteractionRecord.model_fields)
    for forbidden in ("content_ref", "principal_id", "parts"):
        assert forbidden in record_fields  # the record has them ...
        assert forbidden not in gm.INTERACTION_TOOL_FIELDS  # ... the tool never returns them
    finding_fields = set(gm.FindingRow.model_fields)
    assert finding_fields == {"category", "count", "action"}  # no offsets
    assert set(gm.InteractionPartRow.model_fields) == {"part", "char_count"}


def test_every_rule_kind_has_a_fixed_explanation() -> None:
    assert set(RULE_KINDS) <= set(gm.EXPLANATION_TEMPLATES)
    for text in gm.EXPLANATION_TEMPLATES.values():
        assert "{" not in text  # a constant, never a template filled from data
    assert gm.explanation_for("not_a_kind")


def test_window_and_row_ceilings() -> None:
    assert gm.MAX_INTERACTION_ROWS == 50
    assert gm.MAX_INTERACTION_WINDOW_DAYS == 30
