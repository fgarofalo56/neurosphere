"""The example arguments in the tool descriptions are accepted by the tools (issues 489, 511)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from neurosphere_contracts.catalog.v1.model_deployment import ModelDeployment
from neurosphere_contracts.query.v1.structured_query import CatalogEntity
from neurosphere_core.catalog.repo.memory import InMemoryCatalogRepository
from neurosphere_core.copilot.tools import args as tool_args
from neurosphere_core.copilot.tools import builtin, graph
from neurosphere_core.copilot.tools.args import ToolArgs
from neurosphere_core.copilot.tools.builtin import ToolDependencies, build_default_registry
from neurosphere_core.copilot.tools.registry import SCOPE_SHAPED_KEYS

_SCHEMAS = Path(__file__).resolve().parents[4] / "packages" / "contracts" / "schemas"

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


def _examples(usage: str) -> list[dict[str, Any]]:
    texts = usage.split("Example arguments: ")[1:]
    return [
        json.loads(text.replace("<an id a tool returned>", "commercial:c:s:agent:a"))
        for text in texts
    ]


def _example(usage: str) -> dict[str, Any]:
    return _examples(usage)[0]


@pytest.mark.parametrize(("tool", "usage", "model"), USAGES, ids=[u[0] for u in USAGES])
def test_the_example_is_valid_and_names_no_scope(
    tool: str, usage: str, model: type[ToolArgs]
) -> None:
    for example in _examples(usage):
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


def test_the_catalog_usage_says_entity_picks_the_type_and_lists_every_catalog_type() -> None:
    usage = builtin._LIST_USAGE  # pyright: ignore[reportPrivateUsage]
    assert "entity selects the one type that is returned" in usage
    listed = usage.split("one of: ", 1)[1].split(". ", 1)[0].split(", ")
    # Every entity a StructuredQuery accepts, minus the ones search_catalog refuses.
    accepted = set(get_args(CatalogEntity.model_fields["root"].annotation))
    assert set(listed) == accepted - set(builtin._NON_CATALOG_ENTITIES)  # pyright: ignore[reportPrivateUsage]
    entities = [example["query"]["entity"] for example in _examples(usage)]
    assert "model_deployment" in entities and "agent" not in entities
    for example in _examples(usage):
        assert example["query"]["operation"] == "list"
        assert example["query"]["budget"]["max_depth"] == 0


async def test_the_model_deployment_example_returns_every_deployment_and_no_agent(
    harness: Any, scope_factory: Any, agent_factory: Any
) -> None:
    domain = "commercial:contoso:catalog:domain:finance"
    scope = scope_factory([("admin", [domain])], [domain])
    raw = json.loads(
        (
            _SCHEMAS / "catalog/v1/examples/valid/model_deployment.minimal-and-typical.json"
        ).read_text(encoding="utf-8")
    )
    repo = InMemoryCatalogRepository()
    agent = agent_factory("fin-1", domain)
    await repo.create_entity(scope, agent)
    ids = {f"commercial:contoso:foundry:model_deployment:m{n}" for n in range(3)}
    for deployment_id in sorted(ids):
        raw.update(id=deployment_id, customer_id=agent.customer_id.root, domain_id=domain)
        await repo.create_entity(scope, ModelDeployment.model_validate(raw))
    registry = build_default_registry(
        ToolDependencies(
            catalog=repo,
            metrics=harness.metrics,
            recommendations=harness.recs,
            evidence=harness.evidence,
            drafter=harness.drafter,
        )
    )
    arguments = _example(builtin._LIST_USAGE)  # pyright: ignore[reportPrivateUsage]

    result = await registry.invoke("search_catalog", arguments, scope)

    assert {record.record_id for record in result.records} == ids
    assert {record.kind for record in result.records} == {"model_deployment"}


@pytest.mark.parametrize("direction", ["outgoing", "incoming"])
def test_the_directions_named_for_impact_paths_are_accepted(direction: str) -> None:
    usage = graph._USAGE  # pyright: ignore[reportPrivateUsage]
    assert "direction outgoing or incoming" in usage
    example = _example(usage)
    example["query"]["operation"] = "impact_paths"
    example["query"]["traversal"]["direction"] = direction
    graph.GraphQueryArgs.model_validate(example)
