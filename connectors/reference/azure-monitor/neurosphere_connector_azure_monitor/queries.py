"""Fixed KQL templates and validated source identifiers.

Query text is a module constant chosen by source kind. The time window travels in the API's
documented ``timespan`` parameter, so no value is ever interpolated into KQL and no caller or
model can supply query text.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final

__all__ = [
    "APIM_GATEWAY_COLUMNS",
    "APIM_LLM_COLUMNS",
    "APIM_LLM_CONTENT_COLUMNS",
    "APIM_MCP_COLUMNS",
    "APIM_USAGE_METRICS_COLUMNS",
    "APP_INSIGHTS_KINDS",
    "CONTENT_DENYLIST",
    "FOUNDRY_REQUEST_COLUMNS",
    "GENAI_ATTRIBUTE_KEYS",
    "GENAI_COLUMNS",
    "MAX_ROWS",
    "TEMPLATES",
    "CaptureAuthorization",
    "MonitorSource",
    "SourceKind",
    "content_template",
    "template_for",
]

# Fixed row cap per query; reaching it marks the page truncated (the API itself caps at 500,000).
MAX_ROWS: Final = 10_000


class SourceKind(StrEnum):
    LOG_ANALYTICS = "log_analytics"
    APP_INSIGHTS = "app_insights"
    APIM_GATEWAY = "apim_gateway"
    APIM_MCP = "apim_mcp"
    # Application Insights ``customMetrics`` written by the ``llm-emit-token-metric`` policy.
    APIM_USAGE_METRICS = "apim_usage_metrics"
    # GenAI spans in workspace-based Application Insights tables; workspace query API (not in
    # APP_INSIGHTS_KINDS). Dependencies = client/internal spans, requests = server spans.
    APP_GENAI_DEPENDENCIES = "app_genai_dependencies"
    APP_GENAI_REQUESTS = "app_genai_requests"
    # Model calls in the ``RequestResponse`` resource log of a Foundry (Cognitive Services)
    # account; workspace query API.
    FOUNDRY_REQUESTS = "foundry_requests"


#: Kinds queried through the Application Insights query API (source id = App Insights app id).
APP_INSIGHTS_KINDS: Final = frozenset({SourceKind.APP_INSIGHTS, SourceKind.APIM_USAGE_METRICS})

# Workspace-based Application Insights data lives in Log Analytics tables (AppRequests).
_LOG_ANALYTICS_QUERY: Final = (
    "AppRequests"
    " | summarize requests=count(), failed=countif(Success == false)"
    " by TimeGenerated=bin(TimeGenerated, 5m), AppRoleName"
    f" | order by TimeGenerated asc | take {MAX_ROWS}"
)
# Application Insights query API (classic schema table names).
_APP_INSIGHTS_QUERY: Final = (
    "requests"
    " | summarize requests=count(), failed=countif(success == false)"
    " by timestamp=bin(timestamp, 5m)"
    f" | order by timestamp asc | take {MAX_ROWS}"
)

# API Management gateway logs (resource-specific tables). The column lists are an allowlist:
# bodies, headers and trace records are never projected. The window is the request's
# ``timespan``, applied to both tables, never query text. ``GatewayLogs`` and ``GatewayLlmLogs``
# are separate diagnostic categories; with only the first enabled the LLM columns are all null.
APIM_GATEWAY_COLUMNS: Final = (
    "TimeGenerated, CorrelationId, ApiId, ApiRevision, OperationId, ProductId,"
    " ApimSubscriptionId, BackendId, BackendResponseCode, ResponseCode, IsRequestSuccess,"
    " TotalTime, BackendTime, Region, _ResourceId"
)
APIM_LLM_COLUMNS: Final = (
    "ModelName, DeploymentName, PromptTokens, CompletionTokens, TotalTokens,"
    " IsStreamCompletion, ApiVersion"
)
_APIM_GATEWAY_QUERY: Final = (
    f"ApiManagementGatewayLogs | project {APIM_GATEWAY_COLUMNS}"
    " | join kind=leftouter ("
    f"ApiManagementGatewayLlmLog | project CorrelationId, {APIM_LLM_COLUMNS}"
    ") on CorrelationId"
    " | project-away CorrelationId1"
    f" | order by TimeGenerated asc | take {MAX_ROWS}"
)
APIM_MCP_COLUMNS: Final = (
    "TimeGenerated, CorrelationId, ToolName, ToolCount, TransportType, _ResourceId"
)
_APIM_MCP_QUERY: Final = (
    f"ApiManagementGatewayMCPLog | project {APIM_MCP_COLUMNS}"
    f" | order by TimeGenerated asc | take {MAX_ROWS}"
)

# Token metrics from ``llm-emit-token-metric`` (grant fragment dimensions: API ID, Subscription ID,
# x-ns-cost-center). The metric carries no CorrelationId, so it attributes by dimension, never per
# request. Only the three dimension values are extracted; ``customDimensions`` itself is not
# projected, so no other dimension (and nothing body or header shaped) can leave the query.
APIM_USAGE_METRICS_COLUMNS: Final = (
    "timestamp, name, value, valueSum, valueCount, ApiId, SubscriptionId, ['x-ns-cost-center']"
)
_APIM_USAGE_METRICS_QUERY: Final = (
    'customMetrics | where name in ("Prompt Tokens", "Completion Tokens", "Total Tokens")'
    ' | extend ApiId=tostring(customDimensions["API ID"]),'
    ' SubscriptionId=tostring(customDimensions["Subscription ID"]),'
    " ['x-ns-cost-center']=tostring(customDimensions[\"x-ns-cost-center\"])"
    f" | project {APIM_USAGE_METRICS_COLUMNS}"
    f" | order by timestamp asc | take {MAX_ROWS}"
)

# GenAI spans (PRP-141). Metadata only: columns and attribute keys are allowlists, the
# ``Properties`` bag is never projected whole, and content is never selected. Attribute names
# mirror the OTLP edge tables (services/api ingest/otlp_mapping.py); a parity test in
# tests/unit/azure_monitor_ai asserts they stay equal.
OPERATION_ATTR: Final = "gen_ai.operation.name"
AGENT_ID_ATTRS: Final = ("gen_ai.agent.id",)
PROVIDER_ATTRS: Final = ("gen_ai.provider.name", "gen_ai.system", "llm.provider")
MODEL_ATTRS: Final = (
    "gen_ai.response.model",
    "gen_ai.request.model",
    "llm.model_name",
    "llm.request.model",
)
INPUT_TOKEN_ATTRS: Final = (
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.prompt_tokens",
    "llm.usage.prompt_tokens",
)
OUTPUT_TOKEN_ATTRS: Final = (
    "gen_ai.usage.output_tokens",
    "gen_ai.usage.completion_tokens",
    "llm.usage.completion_tokens",
)
CACHED_TOKEN_ATTRS: Final = (
    "gen_ai.usage.cache_read.input_tokens",
    "gen_ai.usage.cached_tokens",
    "llm.usage.cache_read_input_tokens",
)
REASONING_TOKEN_ATTRS: Final = (
    "gen_ai.usage.reasoning.output_tokens",
    "gen_ai.usage.reasoning_tokens",
)
GENAI_COLUMNS: Final = (
    "TimeGenerated",
    "Id",
    "OperationId",
    "ParentId",
    "Success",
    "DurationMs",
    "ItemCount",
    "AppRoleName",
)
GENAI_ATTRIBUTE_KEYS: Final = (
    OPERATION_ATTR,
    *AGENT_ID_ATTRS,
    *PROVIDER_ATTRS,
    *MODEL_ATTRS,
    *INPUT_TOKEN_ATTRS,
    *OUTPUT_TOKEN_ATTRS,
    *CACHED_TOKEN_ATTRS,
    *REASONING_TOKEN_ATTRS,
)
# Names that must never appear in a GenAI template: content and personal-data attributes, columns
# that can carry command text, targets, URLs, identities or the whole attribute bag, and the
# trace, exception and event tables.
CONTENT_DENYLIST: Final = frozenset(
    {
        "gen_ai.input.messages",
        "gen_ai.output.messages",
        "gen_ai.system_instructions",
        "gen_ai.tool.definitions",
        "gen_ai.tool.call.arguments",
        "gen_ai.tool.call.result",
        "gen_ai.evaluation.explanation",
        "gen_ai.prompt",
        "gen_ai.completion",
        "gen_ai.conversation.id",
        "user.id",
        "user.email",
        "user.name",
        "enduser.id",
        "enduser.pseudo.id",
        "client.address",
        "Status.message",
        "db.statement",
        "db.query.text",
        "url.full",
        "http.url",
        "Properties",
        "Measurements",
        "Data",
        "Target",
        "Url",
        "Name",
        "ClientIP",
        "UserId",
        "UserAuthenticatedId",
        "UserAccountId",
        "SessionId",
        "OperationName",
        "AppTraces",
        "AppExceptions",
        "AppEvents",
    }
)


def _genai_query(table: str) -> str:
    # Each allowlisted attribute is extracted to its own bracket-quoted string column; the
    # ``Properties`` bag is read per key and never projected.
    extends = ", ".join(
        f"['{key}']=tostring(Properties[\"{key}\"])" for key in GENAI_ATTRIBUTE_KEYS
    )
    projected = ", ".join((*GENAI_COLUMNS, *(f"['{key}']" for key in GENAI_ATTRIBUTE_KEYS)))
    return (
        f"{table}"
        f' | where isnotempty(tostring(Properties["{OPERATION_ATTR}"]))'
        f" | extend {extends}"
        f" | project {projected}"
        f" | order by TimeGenerated asc | take {MAX_ROWS}"
    )


_APP_GENAI_DEPENDENCIES_QUERY: Final = _genai_query("AppDependencies")
_APP_GENAI_REQUESTS_QUERY: Final = _genai_query("AppRequests")

# Foundry model calls (issue 540). Documented fields of the ``RequestResponse`` category:
# https://learn.microsoft.com/azure/foundry/how-to/diagnostic-logging (per-request token usage).
# The log holds no message content. The caller's object id and IP address are in the same rows and
# are never selected. ``column_ifexists``: ``AzureDiagnostics`` only has the columns some resource
# in the workspace has written. ``AzureOpenAIRequestUsage`` repeats the same calls and is not read.
FOUNDRY_REQUEST_COLUMNS: Final = (
    "TimeGenerated",
    "CorrelationId",
    "DurationMs",
    "HttpStatus",
    "ModelName",
    "ModelVersion",
    "PromptTokens",
    "CompletionTokens",
)
_FOUNDRY_REQUESTS_QUERY: Final = (
    "AzureDiagnostics"
    ' | where ResourceProvider =~ "MICROSOFT.COGNITIVESERVICES" and Category == "RequestResponse"'
    ' | extend Detail=parse_json(tostring(column_ifexists("properties_s", "")))'
    " | extend ModelName=tostring(Detail.modelName)"
    " | where isnotempty(ModelName)"
    ' | extend DurationMs=tolong(column_ifexists("DurationMs", long(null))),'
    ' HttpStatus=coalesce(toint(column_ifexists("resultSignature_d", real(null))),'
    ' toint(column_ifexists("ResultSignature", ""))),'
    " ModelVersion=tostring(Detail.modelVersion),"
    " PromptTokens=tolong(Detail.promptTokens),"
    " CompletionTokens=tolong(Detail.completionTokens)"
    f" | project {', '.join(FOUNDRY_REQUEST_COLUMNS)}"
    f" | order by TimeGenerated asc | take {MAX_ROWS}"
)

TEMPLATES: Final = {
    SourceKind.LOG_ANALYTICS: _LOG_ANALYTICS_QUERY,
    SourceKind.APP_INSIGHTS: _APP_INSIGHTS_QUERY,
    SourceKind.APIM_GATEWAY: _APIM_GATEWAY_QUERY,
    SourceKind.APIM_MCP: _APIM_MCP_QUERY,
    SourceKind.APIM_USAGE_METRICS: _APIM_USAGE_METRICS_QUERY,
    SourceKind.APP_GENAI_DEPENDENCIES: _APP_GENAI_DEPENDENCIES_QUERY,
    SourceKind.APP_GENAI_REQUESTS: _APP_GENAI_REQUESTS_QUERY,
    SourceKind.FOUNDRY_REQUESTS: _FOUNDRY_REQUESTS_QUERY,
}


def template_for(kind: SourceKind) -> str:
    return TEMPLATES[kind]


# APIM message content (PRP-111). Deliberately not a ``SourceKind`` and not in ``TEMPLATES``: the
# only way to this text is ``content_template`` with a ``CaptureAuthorization``. Column names are
# the ones confirmed in README.md "Verified sources: APIM message content".
APIM_LLM_CONTENT_COLUMNS: Final = (
    "TimeGenerated, CorrelationId, SequenceNumber, RequestMessages, ResponseMessages"
)
_PROMPT: Final = "prompt"
_RESPONSE: Final = "response"
_GATEWAY_PARTS: Final = frozenset({_PROMPT, _RESPONSE})
_MAX_PART_CHARS: Final = 32_768  # upper bound of the capture policy contract


def _content_query(columns: str, has_message: str) -> str:
    # Ordered so the chunks of one exchange are adjacent: a row-cap cut can then only leave the
    # last correlation id incomplete.
    return (
        f"ApiManagementGatewayLlmLog | where {has_message}"
        f" | project {columns}"
        " | order by CorrelationId asc, SequenceNumber asc nulls last"
        f" | take {MAX_ROWS}"
    )


_CONTENT_TEMPLATES: Final = MappingProxyType(
    {
        frozenset({_PROMPT}): _content_query(
            "TimeGenerated, CorrelationId, SequenceNumber, RequestMessages",
            "isnotempty(tostring(RequestMessages))",
        ),
        frozenset({_RESPONSE}): _content_query(
            "TimeGenerated, CorrelationId, SequenceNumber, ResponseMessages",
            "isnotempty(tostring(ResponseMessages))",
        ),
        _GATEWAY_PARTS: _content_query(
            APIM_LLM_CONTENT_COLUMNS,
            "isnotempty(tostring(RequestMessages)) or isnotempty(tostring(ResponseMessages))",
        ),
    }
)


def _positive_int(name: str, value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class CaptureAuthorization:
    """Statement that an approved capture policy covers one gateway source and domain.

    Build it from the edge's capture-scope answer with ``from_scope_answer``. ``parts`` holds only
    what this source can supply (``prompt``, ``response``). ``max_part_chars`` is the stored size
    the policy allows; the edge applies it after redaction, this connector never does.
    """

    gateway_source_id: str
    domain_id: str
    parts: frozenset[str]
    max_part_chars: int
    policy_version: int

    def __post_init__(self) -> None:
        for name in ("gateway_source_id", "domain_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.parts, frozenset) or self.parts not in _CONTENT_TEMPLATES:
            raise ValueError("parts must be a frozenset of prompt, response or both")
        if _positive_int("max_part_chars", self.max_part_chars) > _MAX_PART_CHARS:
            raise ValueError(f"max_part_chars must not exceed {_MAX_PART_CHARS}")
        _positive_int("policy_version", self.policy_version)

    @classmethod
    def from_scope_answer(
        cls, answer: Mapping[str, Any], *, gateway_source_id: str, domain_id: str
    ) -> CaptureAuthorization | None:
        """``None`` unless ``allowed is True`` and a gateway part is covered.

        Parts the gateway log cannot supply (tool parts, system instructions) are ignored. An
        allowed answer with a malformed field raises ``ValueError``.
        """
        if answer.get("allowed") is not True:
            return None
        raw = answer.get("parts")
        if not isinstance(raw, list | tuple | set | frozenset):
            raise ValueError("capture scope parts must be a list")
        parts = frozenset(part for part in _GATEWAY_PARTS if part in raw)
        if not parts:
            return None
        return cls(
            gateway_source_id=gateway_source_id,
            domain_id=domain_id,
            parts=parts,
            max_part_chars=_positive_int("max_part_chars", answer.get("max_part_chars")),
            policy_version=_positive_int(
                "capture_policy_version", answer.get("capture_policy_version")
            ),
        )


def content_template(authorization: CaptureAuthorization) -> str:
    """The fixed content query for the authorised parts; nothing is interpolated into it."""
    if not isinstance(authorization, CaptureAuthorization):
        raise TypeError("content_template needs a CaptureAuthorization")
    return _CONTENT_TEMPLATES[authorization.parts]


@dataclass(frozen=True)
class MonitorSource:
    """One workspace or Application Insights app. The id must be a GUID (it enters a URL path)."""

    kind: SourceKind
    source_id: str

    def __post_init__(self) -> None:
        try:
            canonical = str(uuid.UUID(self.source_id))
        except ValueError as exc:
            raise ValueError("source_id must be a GUID") from exc
        object.__setattr__(self, "source_id", canonical)
