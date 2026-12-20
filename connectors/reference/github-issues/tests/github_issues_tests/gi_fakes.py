"""A synthetic GitHub REST fake (``httpx.MockTransport``) and ticket requests for the tests.

Responses are built from the field lists on the official pages (G1, G2, G3 in
docs/connectors/verification/github-issues.md); nothing comes from a live system. The bearer
value is generated per test and only ever compared, never printed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
from neurosphere_connector.write import WriteRequest
from neurosphere_connector_github_issues import (
    CREDENTIAL_NAME,
    GitHubIssuesConnector,
    GitHubTarget,
    InMemoryTicketRecords,
    build_github_issues_connector,
)
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef
from neurosphere_core.incidents.ticketing import (
    TicketFacts,
    TicketLinkFact,
    TicketPlan,
    render_ticket,
    ticket_diff,
    ticket_target_version,
)
from pydantic import SecretStr

REPOSITORY = "example-org/ns-tickets"
HOST = "api.github.com"
VAULT_REF = "https://example-vault.vault.azure.net/secrets/github-issues-test"
INCIDENT = "commercial:acme:neurosphere:incident:inc-1"
TOKEN_VALUE = "test-bearer-" + "x" * 12


def target(repository: str = REPOSITORY, host: str = HOST) -> GitHubTarget:
    base = (
        f"https://{host}" if host == HOST or host.endswith(".ghe.com") else f"https://{host}/api/v3"
    )
    return GitHubTarget(
        host=host,
        base_url=base,
        repository=repository,
        credential=CredentialRef(name=CREDENTIAL_NAME, vault_ref=VAULT_REF),
    )


def plan(marker_hex: str = "a", repository: str = REPOSITORY, host: str = HOST) -> TicketPlan:
    facts = TicketFacts(
        incident_id="inc-1",
        incident_canonical_id=INCIDENT,
        domain_id="commercial:acme:catalog:domain:a",
        severity="high",
        status="open",
        alert_rule_id="violations",
        alert_rule_name="Critical violations",
        links=(TicketLinkFact(kind="policy_violation", ref="violation-v1"),),
        entity_ids=("commercial:acme:foundry:agent:triage-bot",),
        deep_link="https://console.example.test/incidents/detail?incident_id=inc-1",
        marker="nsticket" + marker_hex * 32,
    )
    return TicketPlan(
        system="github_issues",
        host=host,
        repository=repository,
        draft=render_ticket(facts),
        facts=facts,
    )


def request_for(p: TicketPlan, canonical: str = INCIDENT) -> WriteRequest:
    return WriteRequest(
        target=TargetRef(canonical_id=canonical, entity_type="incident"),
        target_version=ticket_target_version(p),
        proposed_diff=ticket_diff(p),
    )


class StaticReader:
    """The worker Key Vault reader shape; counts reads."""

    def __init__(self, value: str = TOKEN_VALUE) -> None:
        self.value = value
        self.reads = 0

    async def read(self, reference: CredentialReference) -> SecretStr:
        self.reads += 1
        return SecretStr(self.value)


@dataclass
class FakeGitHub:
    """In-memory issues for one repository; the switches simulate the documented failures."""

    repository: str = REPOSITORY
    issues: dict[int, dict[str, Any]] = field(default_factory=dict)
    comments: dict[int, list[str]] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    headers: list[dict[str, str]] = field(default_factory=list)
    #: Search finds issues only when True (indexing delay is undocumented).
    search_indexed: bool = True
    #: Create the issue, then lose the response (timeout after send).
    lose_create_response: bool = False
    #: Status to answer every call with (401, 403, 429, 503...), with optional headers.
    fail_status: int | None = None
    fail_headers: dict[str, str] = field(default_factory=dict)
    #: Rewrite the stored issue after creation (simulates someone editing it).
    edit_after_create: dict[str, Any] | None = None
    next_number: int = 41

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _issue_path(self, path: str) -> re.Match[str] | None:
        return re.fullmatch(rf"/repos/{re.escape(self.repository)}/issues/(\d+)(/comments)?", path)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v3")
        self.calls.append((request.method, path))
        self.headers.append(dict(request.headers))
        if self.fail_status is not None:
            return httpx.Response(
                self.fail_status,
                headers=self.fail_headers,
                json={"message": "Bad credentials", "echo": TOKEN_VALUE},
            )
        if request.method == "POST" and path == f"/repos/{self.repository}/issues":
            return self._create(json.loads(request.content), request)
        if request.method == "GET" and path == "/search/issues":
            return self._search(request.url.params.get("q", ""))
        match = self._issue_path(path)
        if match is None:
            return httpx.Response(404, json={"message": "Not Found"})
        number = int(match.group(1))
        issue = self.issues.get(number)
        if issue is None:
            return httpx.Response(404, json={"message": "Not Found"})
        if match.group(2):
            body = json.loads(request.content)["body"]
            self.comments.setdefault(number, []).append(body)
            return httpx.Response(201, json={"id": len(self.comments[number]), "body": body})
        if request.method == "PATCH":
            issue.update(json.loads(request.content))
            return httpx.Response(200, json=issue)
        return httpx.Response(200, json=issue)

    def _create(self, payload: dict[str, Any], request: httpx.Request) -> httpx.Response:
        self.next_number += 1
        number = self.next_number
        issue = {
            "id": 1000 + number,
            "number": number,
            "html_url": f"https://github.com/{self.repository}/issues/{number}",
            "title": payload["title"],
            "body": payload.get("body"),
            "labels": [{"name": n} for n in payload.get("labels", [])],
            "state": "open",
            "state_reason": None,
        }
        self.issues[number] = issue
        if self.edit_after_create is not None:
            issue.update(self.edit_after_create)
        if self.lose_create_response:
            self.lose_create_response = False
            raise httpx.ReadTimeout("response lost", request=request)
        return httpx.Response(201, json=issue)

    def _search(self, query: str) -> httpx.Response:
        found = re.search(r'"(nsticket[0-9a-f]{32})"', query)
        items = []
        if found and self.search_indexed:
            items = [
                {"number": n, "title": i["title"]}
                for n, i in self.issues.items()
                if found.group(1) in (i.get("body") or "")
            ]
        return httpx.Response(200, json={"total_count": len(items), "items": items})

    def created(self) -> int:
        return sum(
            1 for method, path in self.calls if method == "POST" and path.endswith("/issues")
        )


def connector(
    fake: FakeGitHub, reader: StaticReader | None = None, **kwargs: Any
) -> GitHubIssuesConnector:
    return build_github_issues_connector(
        kwargs.pop("target", target()),
        secret_reader=reader or StaticReader(),
        transport=fake.transport(),
        records=kwargs.pop("records", InMemoryTicketRecords()),
    )
