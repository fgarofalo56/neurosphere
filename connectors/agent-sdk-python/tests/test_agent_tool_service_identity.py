"""PRP-79 item 1: tool, service and MCP identity attributes are set when given, absent when not."""

from __future__ import annotations

import json
from typing import Any

import httpx
import neurosphere_agent as ns
import pytest

BASE = "https://edge.example.test"
TOKEN = "ns-tok-identity"  # noqa: S105 - a fixture value, not a credential shape

IDENTITY_SPAN_KEYS = {
    "gen_ai.tool.name",
    "server.service.name",
    "server.service.namespace",
    "mcp.method.name",
    "server.address",
}
IDENTITY_RESOURCE_KEYS = {"service.name", "service.namespace"}


@pytest.fixture(autouse=True)
def _reset() -> Any:
    ns.shutdown()
    yield
    ns.shutdown()


def _send(init_kwargs: dict[str, Any] | None = None, **span_kwargs: Any) -> dict[str, Any]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, json={"accepted": 1})

    ns.init(
        agent_id="a",
        ingest_url=BASE,
        token=TOKEN,
        transport=httpx.MockTransport(handler),
        **(init_kwargs or {}),
    )
    with ns.agent_span(**span_kwargs):
        pass
    ns.shutdown()
    return json.loads(requests[0].content)["resourceSpans"][0]


def _keys(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {i["key"]: next(iter(i["value"].values())) for i in items}


def test_identity_attributes_are_set_when_given() -> None:
    resource_spans = _send(
        {"service_name": "planner", "service_namespace": "agents"},
        tool_name="search_docs",
        service_name="orders-api",
        service_namespace="shop",
        mcp_method="tools/call",
        mcp_server_address="mcp.example.test",
    )
    span = _keys(resource_spans["scopeSpans"][0]["spans"][0]["attributes"])
    assert span["gen_ai.operation.name"] == "execute_tool"
    assert span["gen_ai.tool.name"] == "search_docs"
    assert span["server.service.name"] == "orders-api"
    assert span["server.service.namespace"] == "shop"
    assert span["mcp.method.name"] == "tools/call"
    assert span["server.address"] == "mcp.example.test"
    resource = _keys(resource_spans["resource"]["attributes"])
    assert resource["service.name"] == "planner"
    assert resource["service.namespace"] == "agents"


def test_identity_attributes_are_absent_when_not_given() -> None:
    resource_spans = _send(model="m-1")
    span = resource_spans["scopeSpans"][0]["spans"][0]
    assert not IDENTITY_SPAN_KEYS & set(_keys(span["attributes"]))
    assert not IDENTITY_RESOURCE_KEYS & set(_keys(resource_spans["resource"]["attributes"]))
    # still a complete span
    assert span["traceId"]
    assert span["spanId"]
    assert _keys(span["attributes"])["gen_ai.operation.name"] == "invoke_agent"


def test_explicit_operation_wins_over_tool_default() -> None:
    resource_spans = _send(operation="chat", model="m")
    attrs = _keys(resource_spans["scopeSpans"][0]["spans"][0]["attributes"])
    assert attrs["gen_ai.operation.name"] == "chat"


def test_namespace_without_name_is_not_sent() -> None:
    resource_spans = _send({"service_namespace": "agents"}, service_namespace="shop")
    span = _keys(resource_spans["scopeSpans"][0]["spans"][0]["attributes"])
    assert "server.service.namespace" not in span
    assert not IDENTITY_RESOURCE_KEYS & set(_keys(resource_spans["resource"]["attributes"]))
