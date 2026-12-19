"""Payload models for exactly the verified fields (see the verification file).

Pydantic drops every undeclared key at parse time, so person-level, key-like and content-like
fields never reach an output, a log or a status document. Never modelled: ``partial_key_hint``
(a redacted key fragment), the analytics ``actor`` dimension (the connector never groups by it),
compliance ``email_address``, ``ip_address`` and ``user_agent``, Claude Code ``terminal_type``
and ``organization_id``, workspace ``tags``, ``compartment_id`` and ``external_key_id``, and any
type-specific activity field (chat, file, project ids, ``filename``, ``title``).

Two fields are modelled only to be pseudonymized in memory and are excluded from every dump and
repr: the Claude Code ``actor`` identity (``email_address`` or ``api_key_name``) and the compliance
``actor.user_id``. Callers pass them through ``ctx.pseudonymize`` and keep only the pseudonym.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

__all__ = [
    "ActivityPage",
    "AnalyticsPage",
    "ApiKey",
    "ClaudeCodePage",
    "ClaudeCodeRecord",
    "CostRow",
    "ListPage",
    "UsageRow",
    "Workspace",
]

_BASE: Final = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)
_Count = Annotated[StrictInt, Field(ge=0)]
_Id = Annotated[StrictStr, Field(min_length=1, max_length=128)]
_Stamp = Annotated[StrictStr, Field(max_length=64)]


# -- Usage and Cost Analytics API (beta) ---------------------------------------------------------


class Group(BaseModel):
    """Only the ``model`` dimension: the connector groups by nothing else."""

    model_config = _BASE
    model: Annotated[StrictStr | None, Field(max_length=128)] = None


class UsageMetrics(BaseModel):
    """A count the vendor did not send stays None (unknown), never 0."""

    model_config = _BASE
    uncached_input_tokens: _Count | None = None
    cache_read_input_tokens: _Count | None = None
    output_tokens: _Count | None = None
    total_tokens: _Count | None = None
    requests: _Count | None = None


class UsageRow(BaseModel):
    model_config = _BASE
    starting_at: _Stamp
    ending_at: _Stamp
    group: Group = Field(default_factory=Group)
    usage: UsageMetrics


class CostMetrics(BaseModel):
    """``amount`` is a decimal string in fractional cents (minor units), currency ``USD``."""

    model_config = _BASE
    amount: Annotated[StrictStr, Field(max_length=40)]
    currency: Annotated[StrictStr, Field(min_length=3, max_length=3)]


class CostRow(BaseModel):
    model_config = _BASE
    starting_at: _Stamp
    ending_at: _Stamp
    group: Group = Field(default_factory=Group)
    cost: CostMetrics


class AnalyticsPage(BaseModel):
    model_config = _BASE
    data: list[dict[str, Any]]
    has_more: StrictBool
    next_page: Annotated[StrictStr | None, Field(max_length=4096)] = None
    data_refreshed_at: _Stamp | None = None


# -- Claude Code Analytics API --------------------------------------------------------------------


class CodeActor(BaseModel):
    """The actor identity, held only to be pseudonymized; never dumped or shown."""

    model_config = _BASE
    type: Annotated[StrictStr, Field(max_length=32)]
    email_address: StrictStr | None = Field(default=None, exclude=True, repr=False)
    api_key_name: StrictStr | None = Field(default=None, exclude=True, repr=False)

    @property
    def identity(self) -> str | None:
        raw = self.email_address if self.type == "user_actor" else self.api_key_name
        return f"{self.type}:{raw}" if raw else None


class LinesOfCode(BaseModel):
    model_config = _BASE
    added: _Count | None = None
    removed: _Count | None = None


class CoreMetrics(BaseModel):
    model_config = _BASE
    num_sessions: _Count | None = None
    lines_of_code: LinesOfCode = Field(default_factory=LinesOfCode)
    commits_by_claude_code: _Count | None = None
    pull_requests_by_claude_code: _Count | None = None


class ToolAction(BaseModel):
    model_config = _BASE
    accepted: _Count | None = None
    rejected: _Count | None = None


class ToolActions(BaseModel):
    model_config = _BASE
    edit_tool: ToolAction | None = None
    multi_edit_tool: ToolAction | None = None
    write_tool: ToolAction | None = None
    notebook_edit_tool: ToolAction | None = None


class ModelTokens(BaseModel):
    model_config = _BASE
    input: _Count | None = None
    output: _Count | None = None
    cache_read: _Count | None = None
    cache_creation: _Count | None = None


class EstimatedCost(BaseModel):
    """``amount`` is in cents USD (documented)."""

    model_config = _BASE
    currency: Annotated[StrictStr, Field(min_length=3, max_length=3)]
    amount: Annotated[float, Field(ge=0)]


class ModelBreakdown(BaseModel):
    model_config = _BASE
    model: Annotated[StrictStr | None, Field(max_length=128)] = None
    tokens: ModelTokens = Field(default_factory=ModelTokens)
    estimated_cost: EstimatedCost | None = None


class ClaudeCodeRecord(BaseModel):
    model_config = _BASE
    date: _Stamp
    actor: CodeActor
    customer_type: Annotated[StrictStr | None, Field(max_length=32)] = None
    core_metrics: CoreMetrics = Field(default_factory=CoreMetrics)
    tool_actions: ToolActions = Field(default_factory=ToolActions)
    model_breakdown: list[ModelBreakdown] = Field(default_factory=list)


class ClaudeCodePage(BaseModel):
    model_config = _BASE
    data: list[dict[str, Any]]
    has_more: StrictBool
    next_page: Annotated[StrictStr | None, Field(max_length=4096)] = None


# -- Admin API: workspaces and API keys -----------------------------------------------------------


class DataResidency(BaseModel):
    model_config = _BASE
    workspace_geo: Annotated[StrictStr | None, Field(max_length=32)] = None


class Workspace(BaseModel):
    model_config = _BASE
    id: _Id
    name: Annotated[StrictStr, Field(min_length=1, max_length=256)]
    created_at: _Stamp | None = None
    archived_at: _Stamp | None = None
    data_residency: DataResidency | None = None


class CreatedBy(BaseModel):
    model_config = _BASE
    type: Annotated[StrictStr, Field(max_length=32)]
    id: _Id


class Principal(BaseModel):
    model_config = _BASE
    type: Annotated[StrictStr, Field(max_length=32)]
    user_id: _Id | None = None
    service_account_id: _Id | None = None


class KeyScope(BaseModel):
    model_config = _BASE
    type: Annotated[StrictStr, Field(max_length=32)]
    workspace_id: _Id | None = None


class ApiKey(BaseModel):
    """Inventory metadata of one key. No key value or key hint is modelled."""

    model_config = _BASE
    id: _Id
    name: Annotated[StrictStr, Field(min_length=1, max_length=256)]
    created_at: _Stamp | None = None
    created_by: CreatedBy | None = None
    expires_at: _Stamp | None = None
    key_type: Annotated[StrictStr | None, Field(max_length=32)] = None
    principal: Principal | None = None
    scope: KeyScope | None = None
    status: Annotated[StrictStr | None, Field(max_length=32)] = None


class ListPage(BaseModel):
    model_config = _BASE
    data: list[dict[str, Any]]
    has_more: StrictBool
    last_id: _Id | None = None


# -- Compliance API: Activity Feed ----------------------------------------------------------------


class ActivityActor(BaseModel):
    """Only the actor kind and the user id (pseudonymized in memory, never dumped)."""

    model_config = _BASE
    type: Annotated[StrictStr, Field(max_length=64)]
    user_id: StrictStr | None = Field(default=None, exclude=True, repr=False)


class Activity(BaseModel):
    model_config = _BASE
    id: _Id
    created_at: _Stamp
    type: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    actor: ActivityActor | None = None


class ActivityPage(BaseModel):
    model_config = _BASE
    data: list[dict[str, Any]]
    has_more: StrictBool
    last_id: _Id | None = None
