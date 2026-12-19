"""Claude Code usage aggregates from the Claude Code Analytics API (verification file).

The endpoint returns one UTC day of records PER ACTOR (an email address or an API key name). They
are reduced here, in memory, to organization-level counts for the day: the actor identity passes
``pseudonymize`` only to count distinct actors and is never kept, returned or logged;
``terminal_type`` and ``organization_id`` are never modelled. Only Claude Console-authenticated
usage is covered (subscription sign-ins are not). A day is read only once it ended more than an
hour ago (the documented delay). A partial read (page cap, unreadable record, missing cursor)
emits nothing for that day.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Final

import httpx
from neurosphere_connector.sinks import Pseudonymizer
from neurosphere_connector.vault import SecretValue
from pydantic import ValidationError

from neurosphere_connector_anthropic_claude.aggregate import UNSET, Sum, add, known
from neurosphere_connector_anthropic_claude.client import Budget, get_json
from neurosphere_connector_anthropic_claude.hosts import CLAUDE_CODE_PATH
from neurosphere_connector_anthropic_claude.models import (
    ClaudeCodePage,
    ClaudeCodeRecord,
    ModelBreakdown,
    ToolAction,
)
from neurosphere_connector_anthropic_claude.reports import Metric, feature_of

__all__ = ["MAX_PAGES", "CodeDay", "read_day"]

MAX_PAGES: Final = 20
PAGE_SIZE: Final = 1000
UNREADABLE: Final = "claude_code_unreadable"
TRUNCATED: Final = "claude_code_truncated"
_TOOLS: Final = ("edit_tool", "multi_edit_tool", "write_tool", "notebook_edit_tool")


@dataclass(slots=True)
class _ModelAcc:
    tokens: Sum = UNSET
    cents: Sum = UNSET


@dataclass(slots=True)
class CodeDay:
    reason: str | None = None
    records: int = 0
    actors: set[str] = field(default_factory=set)
    actors_unknown: bool = False
    sessions: Sum = UNSET
    lines_added: Sum = UNSET
    lines_removed: Sum = UNSET
    commits: Sum = UNSET
    pull_requests: Sum = UNSET
    accepted: dict[str, Sum] = field(default_factory=dict)
    rejected: dict[str, Sum] = field(default_factory=dict)
    models: dict[str, _ModelAcc] = field(default_factory=lambda: defaultdict(_ModelAcc))

    def metrics(self) -> list[Metric]:
        users = None if self.actors_unknown else float(len(self.actors))
        out = [
            Metric("active_users", users),
            Metric("interactions", known(self.sessions), "count", "sessions"),
            Metric("interactions", known(self.commits), "count", "commits"),
            Metric("interactions", known(self.pull_requests), "count", "pull-requests"),
            Metric("lines_accepted", known(self.lines_added), "count", "lines-added"),
            Metric("lines_accepted", known(self.lines_removed), "count", "lines-removed"),
        ]
        for tool in _TOOLS:
            name = tool.replace("_", "-")
            accepted, rejected = (
                known(self.accepted.get(tool, UNSET)),
                known(self.rejected.get(tool, UNSET)),
            )
            shown = None if accepted is None or rejected is None else accepted + rejected
            out.append(Metric("suggestions_accepted", accepted, "count", name))
            out.append(Metric("suggestions_shown", shown, "count", name))
        model_tokens = [known(m.tokens) for m in self.models.values()]
        model_cents = [known(m.cents) for m in self.models.values()]
        out.append(Metric("tokens", _sum(model_tokens), "tokens"))
        cents = _sum(model_cents)
        out.append(Metric("cost", None if cents is None else cents / 100, "currency"))
        for feature in sorted(self.models):
            acc = self.models[feature]
            out.append(Metric("tokens", known(acc.tokens), "tokens", feature))
            amount = known(acc.cents)
            out.append(
                Metric("cost", None if amount is None else amount / 100, "currency", feature)
            )
        return out


def _sum(values: list[float | None]) -> float | None:
    acc: Sum = UNSET
    for value in values:
        acc = add(acc, value)
    return known(acc)


def _tool(day: CodeDay, name: str, action: ToolAction | None) -> None:
    accepted = None if action is None else action.accepted
    rejected = None if action is None else action.rejected
    day.accepted[name] = add(day.accepted.get(name, UNSET), accepted)
    day.rejected[name] = add(day.rejected.get(name, UNSET), rejected)


def _model(day: CodeDay, item: ModelBreakdown) -> None:
    acc = day.models[feature_of(item.model, fallback="other") if item.model else "unattributed"]
    t = item.tokens
    parts = (t.input, t.output, t.cache_read, t.cache_creation)
    tokens = None if None in parts else float(sum(p or 0 for p in parts))
    acc.tokens = add(acc.tokens, tokens)
    cost = item.estimated_cost
    cents = cost.amount if cost is not None and cost.currency == "USD" else None
    acc.cents = add(acc.cents, cents)


def _fold(day: CodeDay, record: ClaudeCodeRecord, pseudonymize: Pseudonymizer) -> None:
    day.records += 1
    identity = record.actor.identity
    if identity is None:
        day.actors_unknown = True
    else:
        day.actors.add(pseudonymize(identity))
    core = record.core_metrics
    day.sessions = add(day.sessions, core.num_sessions)
    day.lines_added = add(day.lines_added, core.lines_of_code.added)
    day.lines_removed = add(day.lines_removed, core.lines_of_code.removed)
    day.commits = add(day.commits, core.commits_by_claude_code)
    day.pull_requests = add(day.pull_requests, core.pull_requests_by_claude_code)
    for name in _TOOLS:
        _tool(day, name, getattr(record.tool_actions, name))
    for item in record.model_breakdown:
        _model(day, item)


async def read_day(
    http: httpx.AsyncClient,
    key: SecretValue,
    budget: Budget,
    day: date,
    pseudonymize: Pseudonymizer,
) -> CodeDay:
    out = CodeDay()
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        params = [("starting_at", day.isoformat()), ("limit", str(PAGE_SIZE))]
        if cursor is not None:
            params.append(("page", cursor))
        reply = await get_json(http, CLAUDE_CODE_PATH, params, budget, key)
        if not reply.ok or reply.document is None:
            return CodeDay(reason=reply.reason)
        try:
            page = ClaudeCodePage.model_validate(reply.document)
            records = [ClaudeCodeRecord.model_validate(raw) for raw in page.data]
        except ValidationError:
            return CodeDay(reason=UNREADABLE)
        for record in records:
            if record.date[:10] != day.isoformat():
                return CodeDay(reason=UNREADABLE)
            _fold(out, record, pseudonymize)
        if not page.has_more:
            return out
        if not page.next_page:
            return CodeDay(reason=UNREADABLE)
        cursor = page.next_page
    return CodeDay(reason=TRUNCATED)
