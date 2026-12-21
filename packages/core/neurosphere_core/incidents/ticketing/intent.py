"""The ``ticket_create`` diff: what the confirmation hash binds (PRP-133 items 2 and 5).

The diff is a JSON Patch of ``add`` operations under ``/ticket``: the system, host and repository
the ticket goes to, the exact title and body, the (empty) labels, the state, the marker, the undo
statement and the facts the title and body were rendered from. :func:`plan_from_diff` is strict:
exactly these paths, nothing else, and the title and body must equal :func:`render_ticket` of the
facts byte for byte. So the body the connector sends is the body the approver saw, and a
hand-built diff cannot smuggle free text past the template.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Final

from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from pydantic import ValidationError

from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from neurosphere_core.incidents.ticketing.render import (
    TicketDraft,
    TicketFacts,
    render_ticket,
)

__all__ = [
    "TICKET_DIFF_INVALID",
    "UNDO_STATEMENT",
    "TicketPlan",
    "body_digest",
    "plan_from_diff",
    "ticket_diff",
    "ticket_target_version",
]

TICKET_DIFF_INVALID: Final = "ticket_diff_invalid"
UNDO_STATEMENT: Final = (
    "Undo closes the issue with a comment saying it was created in error; it is never deleted."
)
_REPOSITORY: Final = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_HOST: Final = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62})(?:\.[a-z0-9](?:[a-z0-9-]{0,62}))+$")
_FIELDS: Final = (
    "system",
    "host",
    "repository",
    "title",
    "body",
    "labels",
    "state",
    "marker",
    "undo",
    "facts",
)


@dataclass(frozen=True, slots=True)
class TicketPlan:
    """One ticket to create: where, what and from which facts."""

    system: str
    host: str
    repository: str
    draft: TicketDraft
    facts: TicketFacts

    @property
    def marker(self) -> str:
        return self.facts.marker


def body_digest(body: str) -> str:
    return "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def _values(plan: TicketPlan) -> dict[str, Any]:
    return {
        "system": plan.system,
        "host": plan.host,
        "repository": plan.repository,
        "title": plan.draft.title,
        "body": plan.draft.body,
        "labels": list(plan.draft.labels),
        "state": "open",
        "marker": plan.marker,
        "undo": UNDO_STATEMENT,
        "facts": plan.facts.model_dump(mode="json"),
    }


def ticket_diff(plan: TicketPlan) -> ProposedDiff:
    """The diff the intent carries (and the dry run returns unchanged)."""
    values = _values(plan)
    return ProposedDiff(
        format="json_patch",
        operations=[
            PatchOperation(op="add", path=f"/ticket/{name}", value=values[name]) for name in _FIELDS
        ],
    )


def ticket_target_version(plan: TicketPlan) -> str:
    """Version of the planned ticket: a digest of every diff value (``ticket-v1-<40 hex>``)."""
    canonical = json.dumps(_values(plan), sort_keys=True, separators=(",", ":"))
    return "ticket-v1-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:40]


def _invalid(pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(
        "the ticket diff is not a rendered ticket",
        errors=[ValidationIssue(pointer, detail)],
        reason=TICKET_DIFF_INVALID,
    )


def plan_from_diff(diff: ProposedDiff) -> TicketPlan:
    """Parse and check a ``ticket_create`` diff; raises 422 ``ticket_diff_invalid``.

    Errors name the path and a fixed detail, never a value.
    """
    values: dict[str, Any] = {}
    for index, op in enumerate(diff.operations):
        pointer = f"/proposed_diff/operations/{index}"
        name = op.path.removeprefix("/ticket/")
        if op.op != "add" or name not in _FIELDS or name in values or op.from_ is not None:
            raise _invalid(pointer, "unexpected operation")
        values[name] = op.value
    missing = [name for name in _FIELDS if name not in values]
    if missing:
        raise _invalid("/proposed_diff/operations", "missing ticket fields")
    text = ("system", "host", "repository", "title", "body", "state", "marker", "undo")
    if not all(isinstance(values[name], str) for name in text):
        raise _invalid("/proposed_diff/operations", "ticket fields must be strings")
    if values["labels"] != [] or values["state"] != "open" or values["undo"] != UNDO_STATEMENT:
        raise _invalid("/proposed_diff/operations", "fixed ticket fields changed")
    if not _REPOSITORY.fullmatch(values["repository"]):
        raise _invalid("/ticket/repository", "repository must be owner/name")
    if not _HOST.fullmatch(values["host"]):
        raise _invalid("/ticket/host", "host must be a bare hostname")
    try:
        facts = TicketFacts.model_validate(values["facts"])
    except ValidationError:
        raise _invalid("/ticket/facts", "facts do not match the ticket template") from None
    if facts.marker != values["marker"]:
        raise _invalid("/ticket/marker", "marker does not match the facts")
    rendered = render_ticket(facts)
    if rendered.title != values["title"] or rendered.body != values["body"]:
        raise _invalid("/ticket/body", "title or body differs from the rendered template")
    return TicketPlan(
        system=values["system"],
        host=values["host"],
        repository=values["repository"],
        draft=rendered,
        facts=facts,
    )
