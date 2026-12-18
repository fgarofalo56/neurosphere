"""NeuroSphere Agent SDK for Python.

Instrument an agent in a few lines and send its telemetry to the customer-hosted NeuroSphere
ingest edge::

    import neurosphere_agent as ns

    ns.init()  # NS_AGENT_ID, NS_AGENT_INGEST_URL, NS_AGENT_INGEST_TOKEN
    print(ns.verify_connection())
    with ns.agent_span(model="gpt-4o", provider="azure.ai.openai") as span:
        ...
    ns.shutdown()

What this package sends: OTLP/JSON spans (``/api/v1/ingest/otlp/traces``) and CloudEvents
(``/api/v1/ingest/events``) with a bearer token. Spans and events never carry prompt or response
bodies or tool call arguments and results: every one passes ``clean_outgoing``, and there is no
option to turn that off. Failures are logged by reason code only, and the credential is held in a
``Secret`` so it never appears in ``repr``, logs or exception text.

Interaction content leaves the process only through ``neurosphere_agent.capture``: a separate call
per interaction, off by default, that sends nothing unless the application opts in and the server
says an approved capture policy covers the source and domain.

Cooperative policy guard: ``from neurosphere_agent import guard`` (PRP-114). It asks the
deployment's decision API before a model call, tool use or data access; it is advice, not a
security boundary, and is imported only when the application imports it.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Final

import httpx
from neurosphere_connector_otel_generic.convert import validate_cloudevents
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span, Status, StatusCode

from neurosphere_agent._client import EdgeClient, Reason, events_path, traces_path
from neurosphere_agent._exporter import AgentSpanExporter
from neurosphere_agent._outgoing import clean_outgoing
from neurosphere_agent._secret import Secret
from neurosphere_agent._state import Runtime, current_runtime, replace_runtime, runtime_lock
from neurosphere_agent._verify import ConnectionCheck, from_outcome, not_configured

__all__ = [
    "ConnectionCheck",
    "Reason",
    "Secret",
    "agent_span",
    "dropped_fields",
    "emit_event",
    "flush",
    "init",
    "shutdown",
    "verify_connection",
]

_log = logging.getLogger("neurosphere_agent")

ENV_AGENT_ID: Final = "NS_AGENT_ID"
ENV_INGEST_URL: Final = "NS_AGENT_INGEST_URL"
ENV_INGEST_TOKEN: Final = "NS_AGENT_INGEST_TOKEN"  # noqa: S105 - the variable name, not a value

# Attribute names the ingest edge maps (services/api/neurosphere_api/ingest/otlp_mapping.py).
_AGENT_ID: Final = "gen_ai.agent.id"
_OPERATION: Final = "gen_ai.operation.name"
_MODEL: Final = "gen_ai.request.model"
_PROVIDER: Final = "gen_ai.provider.name"
_INPUT_TOKENS: Final = "gen_ai.usage.input_tokens"
_OUTPUT_TOKENS: Final = "gen_ai.usage.output_tokens"
_CACHED_TOKENS: Final = "gen_ai.usage.cache_read.input_tokens"
_REASONING_TOKENS: Final = "gen_ai.usage.reasoning.output_tokens"
_TOOL_NAME: Final = "gen_ai.tool.name"
_SERVER_SERVICE_NAME: Final = "server.service.name"
_SERVER_SERVICE_NAMESPACE: Final = "server.service.namespace"
_MCP_METHOD: Final = "mcp.method.name"
_SERVER_ADDRESS: Final = "server.address"
_EXECUTE_TOOL: Final = "execute_tool"
_INVOKE_AGENT: Final = "invoke_agent"


def init(
    agent_id: str | None = None,
    ingest_url: str | None = None,
    token: str | None = None,
    *,
    service_name: str | None = None,
    service_namespace: str | None = None,
    timeout_seconds: float = 10.0,
    max_attempts: int = 3,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Install a tracer provider and span exporter. Calling it again is a no-op.

    Arguments fall back to ``NS_AGENT_ID``, ``NS_AGENT_INGEST_URL`` and ``NS_AGENT_INGEST_TOKEN``.
    ``service_name``/``service_namespace`` become the resource ``service.name``/
    ``service.namespace`` the edge uses as the service identity; when omitted none is sent.
    ``transport`` is for tests (a fake edge). Raises ``ValueError`` (naming the missing setting,
    never a value) when the URL or token is absent or the URL is not https (or loopback http).
    """
    with runtime_lock:
        if current_runtime() is not None:
            return
        url = ingest_url or os.environ.get(ENV_INGEST_URL)
        raw_token = token or os.environ.get(ENV_INGEST_TOKEN)
        if not url:
            raise ValueError(f"ingest URL is not set (argument or {ENV_INGEST_URL})")
        if not raw_token:
            raise ValueError(f"ingest token is not set (argument or {ENV_INGEST_TOKEN})")
        client = EdgeClient(
            url,
            Secret(raw_token),
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            transport=transport,
        )
        resource_attrs: dict[str, str] = {}
        if service_name:
            resource_attrs["service.name"] = service_name
        if service_namespace and service_name:
            resource_attrs["service.namespace"] = service_namespace
        exporter = AgentSpanExporter(client)
        provider = TracerProvider(resource=Resource(resource_attrs))
        provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=2000))
        replace_runtime(
            Runtime(agent_id or os.environ.get(ENV_AGENT_ID) or None, client, provider, exporter)
        )


@contextmanager
def agent_span(
    name: str | None = None,
    *,
    agent_id: str | None = None,
    operation: str | None = None,
    model: str | None = None,
    provider: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cached_tokens: int | None = None,
    reasoning_tokens: int | None = None,
    tool_name: str | None = None,
    service_name: str | None = None,
    service_namespace: str | None = None,
    mcp_method: str | None = None,
    mcp_server_address: str | None = None,
    attributes: Mapping[str, Any] | None = None,
) -> Iterator[Span]:
    """One span for an agent step. Only the attributes you pass are set.

    ``operation`` defaults to ``execute_tool`` when ``tool_name`` is given, else ``invoke_agent``.
    ``service_name``/``service_namespace`` name the service this span *called*
    (``server.service.*``); the MCP server ref needs both ``mcp_method`` and
    ``mcp_server_address`` (a bare host, no scheme or port). ``attributes`` is for extra
    attributes; prompt/response bodies and tool call arguments/results among them are dropped
    before sending. An exception marks the span as an error with the exception class name only
    (never its message).
    """
    runtime = current_runtime()
    tracer = runtime.tracer if runtime is not None else trace.get_tracer("neurosphere_agent")
    resolved_operation = operation or (_EXECUTE_TOOL if tool_name else _INVOKE_AGENT)
    values: dict[str, Any] = {
        _AGENT_ID: agent_id or (runtime.agent_id if runtime else None),
        _OPERATION: resolved_operation,
        _MODEL: model,
        _PROVIDER: provider,
        _INPUT_TOKENS: input_tokens,
        _OUTPUT_TOKENS: output_tokens,
        _CACHED_TOKENS: cached_tokens,
        _REASONING_TOKENS: reasoning_tokens,
        _TOOL_NAME: tool_name,
        _SERVER_SERVICE_NAME: service_name,
        _SERVER_SERVICE_NAMESPACE: service_namespace if service_name else None,
        _MCP_METHOD: mcp_method,
        _SERVER_ADDRESS: mcp_server_address,
    }
    merged = {k: v for k, v in values.items() if v is not None}
    for key, value in (attributes or {}).items():
        merged.setdefault(str(key), value)
    span_name = name or (f"{resolved_operation} {tool_name or model or ''}").strip()
    with tracer.start_as_current_span(
        span_name, attributes=merged, record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            yield span
        except BaseException as exc:
            span.set_attribute("error.type", type(exc).__name__)
            span.set_status(Status(StatusCode.ERROR))
            raise


def emit_event(
    event_type: str,
    data: Mapping[str, Any] | None = None,
    *,
    source: str | None = None,
    subject: str | None = None,
    event_id: str | None = None,
) -> ConnectionCheck:
    """Post one CloudEvent (structured JSON) to ``/api/v1/ingest/events``.

    Prompt/response bodies and tool call arguments/results inside ``data`` are dropped. Returns a
    ``ConnectionCheck``; it does not raise for edge or network failures. An invalid envelope
    raises ``ValueError``.
    """
    runtime = current_runtime()
    if runtime is None:
        return not_configured()
    event: dict[str, Any] = {
        "specversion": "1.0",
        "id": event_id or uuid.uuid4().hex,
        "source": source or f"urn:neurosphere:agent:{runtime.agent_id or 'unknown'}",
        "type": event_type,
        "time": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "datacontenttype": "application/json",
    }
    if subject:
        event["subject"] = subject
    if data is not None:
        event["data"] = dict(data)
    clean, counts = clean_outgoing(validate_cloudevents([event])[0])
    if counts:
        _log.info("dropped content fields", extra={"count": sum(counts.values())})
    outcome = runtime.client.post(
        events_path(), json.dumps(clean).encode("utf-8"), "application/cloudevents+json"
    )
    if not outcome.ok:
        _log.warning("event post failed", extra={"code": outcome.reason})
    return from_outcome(outcome)


def verify_connection() -> ConnectionCheck:
    """Check the URL, token and edge with one empty but valid OTLP/JSON traces post.

    The probe is ``{"resourceSpans": []}`` to ``/api/v1/ingest/otlp/traces``: it passes the
    edge's configured-check, authentication, rate limit and media-type check, and ingests no
    data. One attempt, no retry. The result carries a reason code and a plain-English next step;
    it never contains the token or any response body.
    """
    runtime = current_runtime()
    if runtime is None:
        return not_configured()
    outcome = runtime.client.post(
        traces_path(), b'{"resourceSpans":[]}', "application/json", retry=False
    )
    return from_outcome(outcome)


def dropped_fields() -> dict[str, int]:
    """Prompt, response and tool content removed from outgoing spans so far, by field name."""
    runtime = current_runtime()
    return runtime.exporter.dropped if runtime is not None else {}


def flush(timeout_millis: int = 30_000) -> bool:
    """Send every finished span now. True when the batch processor drained in time."""
    runtime = current_runtime()
    return runtime.provider.force_flush(timeout_millis) if runtime is not None else True


def shutdown() -> None:
    """Flush pending spans, then stop the exporter. Safe to call twice; ``init`` may follow."""
    with runtime_lock:
        runtime = replace_runtime(None)
    if runtime is None:
        return
    try:
        runtime.provider.shutdown()  # flushes the batch processor, then the exporter
    finally:
        runtime.client.close()
