"""Payload models for exactly the verified fields (docs/connectors/verification/m365-copilot.md).

Content-like fields (``AccessedResources``, ``Contexts``, ``Messages``, ``ThreadId``, policy text,
plugin names, resource names and urls) are never modelled: pydantic drops every undeclared key at
parse time, so none of them can reach an output, a log or a status document.
"""

from __future__ import annotations

from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

__all__ = [
    "APP_HOSTS",
    "COPILOT_INTERACTION",
    "COPILOT_RECORD_TYPE",
    "CopilotEventData",
    "InteractionRecord",
]

COPILOT_INTERACTION: Final = "CopilotInteraction"
COPILOT_RECORD_TYPE: Final = 261
#: ``AppHost`` values the schema page lists; anything else is reported as ``other``.
APP_HOSTS: Final = frozenset(
    {
        "bing", "teams", "outlook", "office", "devui", "bashtool", "word", "excel", "powerpoint",
        "onenote", "sharepoint", "loop", "whiteboard", "m365app", "m365admincenter", "planner",
        "vivaengage", "vivacopilot", "stream", "assist365", "vivagoals",
    }
)  # fmt: skip


class CopilotEventData(BaseModel):
    """Only ``AppHost`` (and, if present here, ``AgentId``) of the documented event data."""

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)
    app_host: Annotated[StrictStr | None, Field(alias="AppHost", max_length=64)] = None
    agent_id: Annotated[StrictStr | None, Field(alias="AgentId", max_length=512)] = None


class InteractionRecord(BaseModel):
    """One ``Audit.General`` record, read through an allow-list of five keys."""

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)
    operation: Annotated[StrictStr, Field(alias="Operation", max_length=128)]
    record_type: Annotated[StrictInt, Field(alias="RecordType")]
    user_id: Annotated[StrictStr | None, Field(alias="UserId", max_length=512)] = None
    agent_id: Annotated[StrictStr | None, Field(alias="AgentId", max_length=512)] = None
    event_data: Annotated[CopilotEventData | None, Field(alias="CopilotEventData")] = None

    @property
    def is_copilot_interaction(self) -> bool:
        return self.operation == COPILOT_INTERACTION and self.record_type == COPILOT_RECORD_TYPE

    @property
    def app_host(self) -> str:
        host = (self.event_data.app_host if self.event_data else None) or ""
        host = host.strip().lower()
        return host if host in APP_HOSTS else "other"

    @property
    def has_agent(self) -> bool:
        ids = (self.agent_id, self.event_data.agent_id if self.event_data else None)
        return any(bool(i and i.strip()) for i in ids)
