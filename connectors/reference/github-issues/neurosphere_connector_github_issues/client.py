"""The five GitHub REST calls the connector makes (docs/connectors/verification/github-issues.md).

Only verified endpoints are coded: create, get and update an issue (G1), comment on an issue (G2)
and search issues (G3, G4). There is no delete: the REST issues page documents none and undo
closes. Every request carries ``Accept: application/vnd.github+json``,
``X-GitHub-Api-Version: 2022-11-28``, a ``User-Agent`` and the bearer token, which is resolved per
call from the credential broker and never logged, stored or put in an error.

Errors carry a reason code only; a GitHub response body is never read into an error, a log line
or an audit record (it may echo request text). Mapping:

* 401: ``credential_rejected`` (the cached token is dropped so a rotated one is read next);
* 403 or 429 with ``retry-after`` or ``x-ratelimit-remaining: 0``: ``github_rate_limited``
  (retryable); any other 403: ``github_forbidden``;
* 404 or 410 on a write: ``ticket_repository_unavailable``; on a read: "not found";
* 422: ``github_validation_failed``; 5xx, timeouts and transport errors: ``github_unavailable``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Final

import httpx
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
)

__all__ = [
    "API_VERSION",
    "CREDENTIAL_REJECTED",
    "GITHUB_FORBIDDEN",
    "GITHUB_RATE_LIMITED",
    "GITHUB_UNAVAILABLE",
    "GITHUB_VALIDATION_FAILED",
    "REPOSITORY_UNAVAILABLE",
    "USER_AGENT",
    "GitHubIssuesClient",
    "TokenSource",
]

API_VERSION: Final = "2022-11-28"
USER_AGENT: Final = "neurosphere-ticketing/1"
CREDENTIAL_REJECTED: Final = "credential_rejected"
GITHUB_RATE_LIMITED: Final = "github_rate_limited"
GITHUB_FORBIDDEN: Final = "github_forbidden"
GITHUB_UNAVAILABLE: Final = "github_unavailable"
GITHUB_VALIDATION_FAILED: Final = "github_validation_failed"
REPOSITORY_UNAVAILABLE: Final = "ticket_repository_unavailable"

#: Returns the bearer value for one request.
TokenSource = Callable[[], Awaitable[str]]
#: Called after a 401 so the next request resolves the credential again.
RejectHook = Callable[[], Awaitable[None]]


async def _nothing() -> None:
    return None


def _retry_after(response: httpx.Response) -> int | None:
    raw = response.headers.get("retry-after")
    if raw is not None and raw.strip().isdigit():
        return max(1, min(int(raw.strip()), 3600))
    return None


class GitHubIssuesClient:
    """Thin REST client bound to one base URL and one repository."""

    def __init__(
        self,
        *,
        base_url: str,
        repository: str,
        token: TokenSource,
        on_rejected: RejectHook = _nothing,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._repository = repository
        self._token = token
        self._on_rejected = on_rejected
        self._transport = transport
        self._timeout = timeout_seconds

    @property
    def repository(self) -> str:
        return self._repository

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
        read: bool = False,
    ) -> httpx.Response | None:
        bearer = await self._token()
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
            "Authorization": f"Bearer {bearer}",
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(self._timeout),
                follow_redirects=False,
            ) as client:
                response = await client.request(
                    method, f"{self._base}{path}", headers=headers, json=json_body, params=params
                )
        except httpx.HTTPError:
            raise DependencyTransientError(
                "GitHub could not be reached", reason=GITHUB_UNAVAILABLE
            ) from None
        return await self._check(response, read=read)

    async def _check(self, response: httpx.Response, *, read: bool) -> httpx.Response | None:
        status = response.status_code
        if 200 <= status < 300:
            return response
        if status == 401:
            await self._on_rejected()
            raise ForbiddenError("GitHub rejected the credential", reason=CREDENTIAL_REJECTED)
        if status in (403, 429):
            limited = (
                status == 429
                or "retry-after" in response.headers
                or response.headers.get("x-ratelimit-remaining") == "0"
            )
            if limited:
                raise DependencyTransientError(
                    "GitHub rate limit reached",
                    reason=GITHUB_RATE_LIMITED,
                    retry_after_seconds=_retry_after(response),
                )
            raise ForbiddenError("GitHub refused the request", reason=GITHUB_FORBIDDEN)
        if status in (404, 410):
            if read:
                return None
            raise CapabilityUnavailableError(
                REPOSITORY_UNAVAILABLE, "the ticket repository or issue is not available"
            )
        if status == 422:
            raise InvalidSchemaError(
                "GitHub refused the request as invalid", reason=GITHUB_VALIDATION_FAILED
            )
        raise DependencyTransientError("GitHub is unavailable", reason=GITHUB_UNAVAILABLE)

    @staticmethod
    def _json(response: httpx.Response | None) -> dict[str, Any]:
        if response is None:
            return {}
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise DependencyTransientError(
                "GitHub returned an unexpected answer", reason=GITHUB_UNAVAILABLE
            )
        return data

    async def create_issue(self, *, title: str, body: str, labels: list[str]) -> dict[str, Any]:
        """``POST /repos/{owner}/{repo}/issues`` (G1)."""
        response = await self._send(
            "POST",
            f"/repos/{self._repository}/issues",
            json_body={"title": title, "body": body, "labels": labels},
        )
        return self._json(response)

    async def get_issue(self, number: int) -> dict[str, Any] | None:
        """``GET /repos/{owner}/{repo}/issues/{issue_number}`` (G1); ``None`` on 404/410."""
        response = await self._send("GET", f"/repos/{self._repository}/issues/{number}", read=True)
        return None if response is None else self._json(response)

    async def close_issue(self, number: int) -> dict[str, Any]:
        """``PATCH .../issues/{issue_number}`` with ``state`` closed, ``not_planned`` (G1)."""
        response = await self._send(
            "PATCH",
            f"/repos/{self._repository}/issues/{number}",
            json_body={"state": "closed", "state_reason": "not_planned"},
        )
        return self._json(response)

    async def add_comment(self, number: int, body: str) -> None:
        """``POST .../issues/{issue_number}/comments`` (G2)."""
        await self._send(
            "POST",
            f"/repos/{self._repository}/issues/{number}/comments",
            json_body={"body": body},
        )

    async def search_marker(self, marker: str) -> list[int]:
        """``GET /search/issues`` for the visible marker line (G3, G4); best effort only."""
        query = f'"{marker}" in:body repo:{self._repository} is:issue'
        response = await self._send(
            "GET", "/search/issues", params={"q": query, "per_page": "5"}, read=True
        )
        items = self._json(response).get("items") if response is not None else None
        numbers: list[int] = []
        for item in items if isinstance(items, list) else []:
            number = item.get("number") if isinstance(item, dict) else None
            if isinstance(number, int) and not isinstance(number, bool) and number > 0:
                numbers.append(number)
        return numbers
