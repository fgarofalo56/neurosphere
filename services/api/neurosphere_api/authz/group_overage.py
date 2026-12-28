"""Opt-in Microsoft Graph lookup for a token with a group overage (issue #331).

A person in more than 200 groups gets a token without a ``groups`` claim; the token names a source
to ask instead (``_claim_names`` and ``_claim_sources``).
https://learn.microsoft.com/entra/identity-platform/id-token-claims-reference#groups-overage-claim

This resolver asks Graph which groups the person is in and answers only with the ones the
deployment's role mapping names. The deriver treats those exactly like values of the claim.

* The endpoint in the token is never read. The URL is built from the deployment cloud's fixed Graph
  host and the validated object id: ``POST /v1.0/users/{id}/getMemberObjects`` with
  ``{"securityEnabledOnly": false}``.
  https://learn.microsoft.com/graph/api/directoryobject-getmemberobjects
* The token sent is the API's own managed identity. That page names ``User.ReadBasic.All`` and
  ``GroupMember.Read.All`` as the least privileged application permissions. No live call was made
  from this repository: that they are enough in each cloud is UNVERIFIED.
* Whether Graph splits a long answer into pages is UNVERIFIED. An answer with a next link, too many
  ids or too many bytes is refused whole; the link is never followed.
* An answer is kept until the token it was made for expires, under that token (object id, issued-at
  and expiry), never under the person alone. A failure is kept for :data:`FAILURE_SECONDS`.
* Every failure raises ``dependency_transient``; the deriver then applies no group entry.

No log line, message or cache entry holds a token, and no message names a person or a group.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol
from weakref import WeakValueDictionary

import httpx
from neurosphere_core.auth.jwt import Clock, VerifiedClaims
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import DependencyTransientError

__all__ = ["GRAPH_HOSTS", "GraphGroupResolver"]

GRAPH_HOSTS: Final[Mapping[CloudName, str]] = {
    CloudName.COMMERCIAL: "graph.microsoft.com",
    CloudName.GOVERNMENT: "graph.microsoft.us",
}
MAX_GROUP_IDS: Final = 10_000
MAX_RESPONSE_BYTES: Final = 1024 * 1024
MAX_CACHED_TOKENS: Final = 4096
FAILURE_SECONDS: Final = 60.0
#: Shorter than the deriver's own bound, so that a hung Graph is remembered as a failure.
LOOKUP_SECONDS: Final = 1.5

_TokenKey = tuple[str, float, float]


class _AccessToken(Protocol):
    @property
    def token(self) -> str: ...


class TokenCredential(Protocol):
    async def get_token(self, *scopes: str) -> _AccessToken: ...


@dataclass(frozen=True, slots=True)
class _Answer:
    #: The mapped groups the person is in, or ``None`` after a failure with ``reason``.
    groups: frozenset[str] | None
    until: float
    reason: str = ""


def _failed(reason: str) -> DependencyTransientError:
    return DependencyTransientError("group memberships cannot be resolved", reason=reason)


class GraphGroupResolver:
    """``GroupOverageResolver`` over Microsoft Graph (see the module docstring)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        credential: TokenCredential,
        *,
        cloud: CloudName,
        clock: Clock,
    ) -> None:
        self._client = client
        self._credential = credential
        self._host = GRAPH_HOSTS[cloud]
        self._clock = clock
        self._answers: OrderedDict[_TokenKey, _Answer] = OrderedDict()
        self._locks: WeakValueDictionary[_TokenKey, asyncio.Lock] = WeakValueDictionary()

    async def mapped_groups(self, claims: VerifiedClaims, wanted: frozenset[str]) -> frozenset[str]:
        key = (claims.object_id, claims.issued_at.timestamp(), claims.expires_at.timestamp())
        # A page load sends several requests with one token: the first asks, the others wait.
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            answer = self._answers.get(key)
            if answer is None or self._clock() >= answer.until:
                answer = await self._ask(key, claims, wanted)
        if answer.groups is None:
            raise _failed(answer.reason)
        return answer.groups & wanted

    def _remember(self, key: _TokenKey, answer: _Answer) -> None:
        self._answers[key] = answer
        self._answers.move_to_end(key)
        while len(self._answers) > MAX_CACHED_TOKENS:
            self._answers.popitem(last=False)

    def _remember_failure(self, key: _TokenKey, reason: str | None) -> None:
        until = min(self._clock() + FAILURE_SECONDS, key[2])
        self._remember(key, _Answer(None, until, reason or "graph_unavailable"))

    async def _ask(self, key: _TokenKey, claims: VerifiedClaims, wanted: frozenset[str]) -> _Answer:
        try:
            async with asyncio.timeout(LOOKUP_SECONDS):
                found = await self._member_objects(claims.object_id)
        except TimeoutError:
            self._remember_failure(key, "graph_timeout")
            raise _failed("graph_timeout") from None
        except DependencyTransientError as exc:
            self._remember_failure(key, exc.reason)
            raise
        answer = _Answer(found & wanted, key[2])
        self._remember(key, answer)
        return answer

    async def _member_objects(self, object_id: str) -> frozenset[str]:
        try:
            user = str(uuid.UUID(object_id))
        except ValueError:
            raise _failed("graph_object_id_invalid") from None
        try:
            access = await self._credential.get_token(f"https://{self._host}/.default")
        except Exception as exc:
            raise _failed("graph_token_unavailable") from exc
        return _group_ids(await self._post(user, access.token))

    async def _post(self, user: str, bearer: str) -> bytes:
        body = bytearray()
        try:
            async with self._client.stream(
                "POST",
                f"https://{self._host}/v1.0/users/{user}/getMemberObjects",
                json={"securityEnabledOnly": False},
                headers={"Authorization": f"Bearer {bearer}"},
                follow_redirects=False,
            ) as response:
                if response.status_code != httpx.codes.OK:
                    forbidden = response.status_code in (401, 403)
                    raise _failed("graph_forbidden" if forbidden else "graph_unavailable")
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise _failed("graph_result_too_large")
        except httpx.HTTPError as exc:
            raise _failed("graph_unavailable") from exc
        return bytes(body)


def _group_ids(body: bytes) -> frozenset[str]:
    try:
        document: Any = json.loads(body)
    except ValueError:
        raise _failed("graph_result_invalid") from None
    ids = document.get("value") if isinstance(document, dict) else None
    if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
        raise _failed("graph_result_invalid")
    if "@odata.nextLink" in document:
        raise _failed("graph_result_incomplete")
    if len(ids) > MAX_GROUP_IDS:
        raise _failed("graph_result_too_large")
    return frozenset(item.lower() for item in ids)
