"""The argument schema offered to the model is smaller, and still true (issue 718)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from neurosphere_contracts.query.v1.structured_query import StructuredQuery
from neurosphere_core.copilot.tools import args as tool_args
from neurosphere_core.copilot.tools import builtin, graph
from neurosphere_core.copilot.tools.args import ToolArgs
from neurosphere_core.copilot.tools.errors import ToolBudgetError
from neurosphere_core.copilot.tools.model_schema import model_parameters

LIST_QUERY: dict[str, Any] = {
    "schema_version": "1.0.0",
    "operation": "list",
    "entity": "agent",
    "budget": {"timeout_ms": 5000, "limit": 5, "max_depth": 0},
}
AGGREGATE_QUERY: dict[str, Any] = {**LIST_QUERY, "operation": "aggregate", "entity": "cost_record"}

#: One valid value for each clause a tool may refuse.
CLAUSES: dict[str, Any] = {
    "cursor": "abc",
    "fields": ["agent_id"],
    "group_by": ["agent_id"],
    "sort": [{"field": "agent_id", "direction": "asc"}],
    "traversal": {
        "start_ids": ["commercial:c:s:agent:a"],
        "relations": ["reads"],
        "direction": "both",
    },
    "aggregations": [{"op": "count", "as": "n"}],
    "time_bucket": "day",
}
FILTERS: dict[str, dict[str, Any]] = {
    "BooleanFilter": {"field": "locked", "op": "eq", "value": True},
    "KeywordFilter": {"field": "cloud", "op": "eq", "value": "commercial"},
    "MoneyFilter": {"field": "amount", "op": "gt", "value": "1"},
    "NumberFilter": {"field": "retries", "op": "eq", "value": 1},
    "TimeFilter": {"field": "event_time", "op": "gt", "value": "2026-01-01T00:00:00Z"},
}
QUERY_TOOLS: list[tuple[type[ToolArgs], dict[str, Any], frozenset[str]]] = [
    (tool_args.SearchCatalogArgs, LIST_QUERY, frozenset({"lifecycle_status", "domain_id"})),
    (tool_args.ListRecommendationsArgs, LIST_QUERY, frozenset({"kind", "domain_id"})),
    (tool_args.CostSummaryArgs, AGGREGATE_QUERY, frozenset({"domain_id"})),
]
IDS = [tool[0].__name__ for tool in QUERY_TOOLS]


def _size(schema: dict[str, Any]) -> int:
    return len(json.dumps(schema))


@pytest.mark.parametrize(("model", "query", "_supported"), QUERY_TOOLS, ids=IDS)
def test_every_clause_left_out_is_one_the_tool_refuses(
    model: type[ToolArgs], query: dict[str, Any], _supported: frozenset[str]
) -> None:
    assert model.refused_query_fields
    for name in model.refused_query_fields:
        parsed = StructuredQuery.model_validate({**query, name: CLAUSES[name]})
        with pytest.raises(ToolBudgetError):
            builtin._require_query(parsed, query["operation"])  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(("model", "query", "supported"), QUERY_TOOLS, ids=IDS)
def test_every_filter_kind_left_out_is_one_the_tool_refuses(
    model: type[ToolArgs], query: dict[str, Any], supported: frozenset[str]
) -> None:
    assert model.refused_filters
    for name in model.refused_filters:
        parsed = StructuredQuery.model_validate({**query, "filters": [FILTERS[name]]})
        with pytest.raises(ToolBudgetError):
            builtin._filter_values(parsed, "domain_id", supported)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(("model", "_query", "_supported"), QUERY_TOOLS, ids=IDS)
def test_a_query_tool_costs_less_than_half_of_its_generated_schema(
    model: type[ToolArgs], _query: dict[str, Any], _supported: frozenset[str]
) -> None:
    assert _size(model_parameters(model)) < _size(model.model_json_schema()) / 2


@pytest.mark.parametrize(
    "model",
    [
        *(tool[0] for tool in QUERY_TOOLS),
        tool_args.EvidenceArgs,
        tool_args.ProposeActionArgs,
        graph.GraphQueryArgs,
    ],
    ids=lambda m: m.__name__,
)
def test_every_reference_resolves_and_required_fields_stay(model: type[ToolArgs]) -> None:
    full = model.model_json_schema()
    offered = model_parameters(model)
    text = json.dumps(offered)
    for ref in {part.split('"')[0] for part in text.split("#/$defs/")[1:]}:
        assert ref in offered["$defs"], ref
    assert offered["required"] == full["required"]
    assert set(offered["properties"]) == set(full["properties"])
    assert offered["additionalProperties"] is False
    assert "validators.py" not in text


def test_the_graph_tool_keeps_its_traversal() -> None:
    query = model_parameters(graph.GraphQueryArgs)["$defs"]["StructuredQuery"]
    assert "traversal" in query["properties"]


def test_an_argument_named_title_is_kept_and_field_help_stays() -> None:
    from pydantic import Field

    class Named(ToolArgs):
        title: str = Field(description="What to call it")

    offered = model_parameters(Named)
    assert offered["properties"] == {"title": {"type": "string", "description": "What to call it"}}
    assert offered["required"] == ["title"]
