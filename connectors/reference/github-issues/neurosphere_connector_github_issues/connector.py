"""``GitHubIssuesConnector``: the ``ticket_create`` write connector (PRP-133 item 3).

The action executor is the only caller of ``apply`` and ``rollback``; the API only dry-runs.

* ``dry_run`` parses the diff with :func:`plan_from_diff` (exactly the rendered template, byte
  for byte), checks the target is the incident the facts name, that the repository and host are
  the CONFIGURED ones (never taken from the request) and that ``target_version`` is the ticket's
  digest, runs the content guard again, and returns the diff unchanged: the confirmation hash
  binds exactly the issue that will be created, including the undo statement.
* ``apply`` creates the issue with the approved title and body (never re-rendered) and records
  the returned number under the marker BEFORE returning. Guards against a second issue, in
  order: the executor's own rule (one apply per intent, never repeated once ``applying`` was
  written), this connector's record of the marker, then a best-effort ``in:body`` search for
  the visible marker line (search is rate limited and its consistency is not documented).
* ``verify`` reads the issue back by NUMBER (from the record; after a lost create response, from
  a marker search hit whose body really carries the marker) and compares title, body digest,
  labels and state. A missing or changed issue is a mismatch, never a success.
* ``rollback`` closes the issue with a comment saying it was created in error
  (``state_reason`` ``not_planned``). A ticket is never deleted (GD-29).

Records live in the injected :class:`TicketRecords`. The default is per process: after a worker
restart the number is found again by the marker search, and if search has not indexed the issue
yet, verify reports a mismatch and the executor fails the intent ``apply_not_observed`` for the
operator. It never creates a second issue (it never re-applies).
"""

from __future__ import annotations

import logging
from typing import Any, Final, Protocol

from neurosphere_connector import HealthReport, HealthTracker, build_manifest
from neurosphere_connector.write import (
    ApplyResult,
    DryRunResult,
    OperationCheck,
    RollbackResult,
    VerifyResult,
    WriteRequest,
)
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest, Granularity
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, ValidationIssue
from neurosphere_core.incidents.ticketing import (
    GITHUB_ISSUES,
    GITHUB_ISSUES_CONNECTOR,
    MARKER_LINE_PREFIX,
    TICKET_CREATE_KIND,
    TICKET_DIFF_INVALID,
    TICKET_ENTITY_TYPE,
    TicketBodyGuard,
    TicketPlan,
    body_digest,
    plan_from_diff,
    rollback_comment,
    ticket_target_version,
)
from neurosphere_core.incidents.ticketing.settings import GitHubTarget

from neurosphere_connector_github_issues.client import GitHubIssuesClient

__all__ = [
    "DOCUMENTATION_URL",
    "REPOSITORY_NOT_ALLOWED",
    "GitHubIssuesConnector",
    "InMemoryTicketRecords",
    "TicketRecords",
    "github_issues_manifest",
]

DOCUMENTATION_URL: Final = "https://docs.github.com/en/rest/issues/issues"
REPOSITORY_NOT_ALLOWED: Final = "ticket_repository_not_allowed"
_log = logging.getLogger("neurosphere_connector_github_issues")


class TicketRecords(Protocol):
    """Marker -> issue number, written right after the create call returns."""

    async def get(self, marker: str) -> int | None: ...

    async def put(self, marker: str, number: int) -> None: ...


class InMemoryTicketRecords:
    """Per-process records (see the module docstring for the restart case)."""

    def __init__(self) -> None:
        self._numbers: dict[str, int] = {}

    async def get(self, marker: str) -> int | None:
        return self._numbers.get(marker)

    async def put(self, marker: str, number: int) -> None:
        self._numbers.setdefault(marker, number)


def github_issues_manifest(target: GitHubTarget) -> ConnectorManifest:
    return build_manifest(
        name=GITHUB_ISSUES_CONNECTOR,
        version="1.0.0",
        capabilities=["health_reporting"],
        supported_clouds=["commercial"],
        granularity=Granularity(time_grain="unknown", subject_level="unknown"),
        credential_refs=[target.credential],
        write_actions=[TICKET_CREATE_KIND],
        documentation_url=DOCUMENTATION_URL,
    )


def _normalised(text: str) -> str:
    return text.replace("\r\n", "\n")


def _invalid(pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(
        "the ticket request does not match the approved ticket",
        errors=[ValidationIssue(pointer, detail)],
        reason=TICKET_DIFF_INVALID,
    )


class GitHubIssuesConnector:
    """A ``WriteConnector`` for ``ticket_create`` against ONE configured repository."""

    def __init__(
        self,
        target: GitHubTarget,
        client: GitHubIssuesClient,
        *,
        records: TicketRecords | None = None,
        guard: TicketBodyGuard | None = None,
    ) -> None:
        self._target = target
        self._client = client
        self._records: TicketRecords = records or InMemoryTicketRecords()
        self._guard = guard or TicketBodyGuard()
        self._manifest = github_issues_manifest(target)
        self._tracker = HealthTracker()

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    async def health(self) -> HealthReport:
        """``unknown`` until a call ran; no network call."""
        return self._tracker.snapshot()

    @property
    def advisory(self) -> bool:
        return False

    @property
    def target(self) -> GitHubTarget:
        return self._target

    # -- checks ---------------------------------------------------------------------------------

    def _plan(self, request: WriteRequest) -> TicketPlan:
        if request.target.entity_type != TICKET_ENTITY_TYPE:
            raise _invalid("/target/entity_type", "a ticket targets an incident")
        plan = plan_from_diff(request.proposed_diff)
        if plan.system != GITHUB_ISSUES:
            raise _invalid("/ticket/system", "this connector writes GitHub issues only")
        if plan.repository != self._target.repository or plan.host != self._target.host:
            raise ForbiddenError(
                "tickets go to the configured repository only", reason=REPOSITORY_NOT_ALLOWED
            )
        if plan.facts.incident_canonical_id != request.target.canonical_id:
            raise _invalid("/target/canonical_id", "the facts name another incident")
        if request.target_version != ticket_target_version(plan):
            raise _invalid("/target_version", "the version is not the ticket digest")
        self._guard.check({"/title": plan.draft.title, "/body": plan.draft.body})
        return plan

    async def _search(self, plan: TicketPlan) -> int | None:
        """A marker hit whose body really carries the marker line; best effort, never raises."""
        try:
            for number in await self._client.search_marker(plan.marker):
                issue = await self._client.get_issue(number)
                body = issue.get("body") if issue is not None else None
                if isinstance(body, str) and f"{MARKER_LINE_PREFIX}{plan.marker}" in body:
                    return number
        except Exception as exc:
            _log.warning(
                "ticket marker search unavailable",
                extra={"event": "ticket.search_failed", "reason": getattr(exc, "reason", None)},
            )
        return None

    async def _number(self, plan: TicketPlan) -> int | None:
        number = await self._records.get(plan.marker)
        if number is not None:
            return number
        found = await self._search(plan)
        if found is not None:
            await self._records.put(plan.marker, found)
        return found

    # -- WriteConnector -------------------------------------------------------------------------

    async def dry_run(self, request: WriteRequest) -> DryRunResult:
        self._plan(request)
        return DryRunResult(
            target=request.target,
            target_version=request.target_version,
            planned_diff=request.proposed_diff,
            would_change=True,
        )

    async def apply(self, request: WriteRequest) -> ApplyResult:
        plan = self._plan(request)
        number = await self._number(plan)
        if number is None:
            created = await self._client.create_issue(
                title=plan.draft.title, body=plan.draft.body, labels=list(plan.draft.labels)
            )
            value = created.get("number")
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise _invalid("/ticket", "GitHub returned no issue number")
            number = value
            await self._records.put(plan.marker, number)
        _log.info(
            "ticket created",
            extra={"event": "ticket.created", "connector": GITHUB_ISSUES_CONNECTOR},
        )
        return ApplyResult(
            target=request.target,
            version_before=request.target_version,
            version_after=f"issue-{number}",
            applied_diff=request.proposed_diff,
            rollback_token=str(number),
        )

    async def verify(self, request: WriteRequest) -> VerifyResult:
        plan = self._plan(request)
        number = await self._number(plan)
        issue = await self._client.get_issue(number) if number is not None else None
        observed: dict[str, Any] = {}
        if issue is not None:
            labels = issue.get("labels")
            body = issue.get("body")
            observed = {
                "number": number,
                "title": issue.get("title"),
                "body_digest": body_digest(_normalised(body)) if isinstance(body, str) else None,
                "labels": sorted(
                    str(label.get("name"))
                    for label in (labels if isinstance(labels, list) else [])
                    if isinstance(label, dict)
                ),
                "state": issue.get("state"),
            }
        wanted = {
            "title": plan.draft.title,
            "body_digest": body_digest(_normalised(plan.draft.body)),
            "labels": sorted(plan.draft.labels),
            "state": "open",
        }
        checks = tuple(
            OperationCheck(
                op="test",
                path=f"/ticket/{name}",
                matched=bool(observed) and observed.get(name) == value,
                observed=observed.get(name) if name != "title" else None,
                verifiable=bool(observed),
                reason=None if observed else "ticket_not_found",
            )
            for name, value in wanted.items()
        )
        return VerifyResult(
            target=request.target,
            requested_diff=request.proposed_diff,
            observed_state={"ticket": observed},
            observed_version=f"issue-{number}" if issue is not None else None,
            checks=checks,
        )

    async def rollback(self, applied: ApplyResult) -> RollbackResult:
        plan = plan_from_diff(applied.applied_diff)
        if plan.repository != self._target.repository or plan.host != self._target.host:
            raise ForbiddenError(
                "tickets go to the configured repository only", reason=REPOSITORY_NOT_ALLOWED
            )
        number = _number_from(applied) or await self._number(plan)
        if number is None:
            return RollbackResult(target=applied.target, status="not_needed")
        issue = await self._client.get_issue(number)
        if issue is None:
            return RollbackResult(target=applied.target, status="not_needed")
        if issue.get("state") != "closed":
            # Comment first, then close: a crash between the two leaves an open issue that the
            # retry comments on again (a possible second comment), never a silent close.
            await self._client.add_comment(number, rollback_comment(plan.marker))
            await self._client.close_issue(number)
        return RollbackResult(
            target=applied.target, status="rolled_back", version_after=f"issue-{number}-closed"
        )


def _number_from(applied: ApplyResult) -> int | None:
    for raw in (applied.rollback_token, (applied.version_after or "").removeprefix("issue-")):
        if raw and raw.isdigit() and not raw.startswith("0"):
            return int(raw)
    return None
