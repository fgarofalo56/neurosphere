# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from ...admin.v1 import common
from ...audit.v1 import audit_record
from ...catalog.v1 import common as common_1


class TicketRef(BaseModel):
    """
    Reference to a ticket created in an external tracker for an incident (PRP-110; written by PRP-133 after the governed ticket_create action verified the ticket). Ids and a link only: no ticket title, body or comment is stored here. The url carries no query string, fragment or userinfo, so no signed or credential-bearing link can be stored.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    system: Literal["github_issues", "servicenow", "jira"]
    """
    Ticket system the ticket lives in. Open-ended: readers must tolerate unknown values.
    """
    ticket_key: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9#._/-]{1,128}$")]
    """
    The system's own ticket reference, such as an issue number or a project key and number. An identifier, not a credential.
    """
    url: common.HttpsUrl
    """
    HTTPS link to the ticket with no query string, fragment or userinfo.
    """
    created_at: common_1.Timestamp
    intent_id: audit_record.Uuid
    """
    Id of the ticket_create action intent that created the ticket.
    """
    audit_id: audit_record.Uuid
    """
    Id of the audit record written for the creation.
    """
