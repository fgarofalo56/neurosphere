"""The example arguments in the tool descriptions are accepted by the tools (issues 489, 511)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from neurosphere_core.copilot.tools import args as tool_args
from neurosphere_core.copilot.tools import builtin, graph
from neurosphere_core.copilot.tools.args import ToolArgs
from neurosphere_core.copilot.tools.registry import SCOPE_SHAPED_KEYS

# Private on purpose: the usage text is what this test is about.
USAGES: list[tuple[str, str, type[ToolArgs]]] = [
    ("search_catalog", builtin._LIST_USAGE, tool_args.SearchCatalogArgs),  # pyright: ignore[reportPrivateUsage]
    ("get_cost_summary", builtin._COST_USAGE, tool_args.CostSummaryArgs),  # pyright: ignore[reportPrivateUsage]
    (
        "list_recommendations",
        builtin._RECOMMENDATION_USAGE,  # pyright: ignore[reportPrivateUsage]
        tool_args.ListRecommendationsArgs,
    ),
    ("graph_query", graph._USAGE, graph.GraphQueryArgs),  # pyright: ignore[reportPrivateUsage]
]


def _example(usage: str) -> dict[str, Any]:
    text = usage.split("Example arguments: ", 1)[1]
    return json.loads(text.replace("<an id a tool returned>", "commercial:c:s:agent:a"))


@pytest.mark.parametrize(("tool", "usage", "model"), USAGES, ids=[u[0] for u in USAGES])
def test_the_example_is_valid_and_names_no_scope(
    tool: str, usage: str, model: type[ToolArgs]
) -> None:
    example = _example(usage)
    model.model_validate(example)
    keys = {k.replace("_", "").lower() for k in (*example, *example["query"])}
    assert keys.isdisjoint(SCOPE_SHAPED_KEYS), tool


def test_the_example_values_pass_the_handler_rules() -> None:
    """The limits the handlers add on top of the schema: operation, depth, relation, entity."""
    examples = {tool: _example(usage)["query"] for tool, usage, _ in USAGES}
    for tool in ("search_catalog", "list_recommendations"):
        assert examples[tool]["operation"] == "list"
        assert examples[tool]["budget"]["max_depth"] == 0
    assert examples["list_recommendations"]["entity"] == "recommendation"
    cost = examples["get_cost_summary"]
    assert cost["operation"] == "aggregate" and cost["budget"]["max_depth"] == 0
    assert cost["time_range"] and cost["time_bucket"] in ("day", "hour")
    walk = examples["graph_query"]
    assert set(walk["traversal"]["relations"]) <= set(graph.COPILOT_RELATIONS)
    assert 1 <= walk["budget"]["max_depth"] <= graph.MAX_GRAPH_DEPTH


@pytest.mark.parametrize("direction", ["outgoing", "incoming"])
def test_the_directions_named_for_impact_paths_are_accepted(direction: str) -> None:
    usage = graph._USAGE  # pyright: ignore[reportPrivateUsage]
    assert "direction outgoing or incoming" in usage
    example = _example(usage)
    example["query"]["operation"] = "impact_paths"
    example["query"]["traversal"]["direction"] = direction
    graph.GraphQueryArgs.model_validate(example)
