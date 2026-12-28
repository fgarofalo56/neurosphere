"""A signed-in session with one Vault or OpenBao server (Kubernetes auth method).

``POST /v1/auth/kubernetes/login`` with ``{"role", "jwt"}`` answers ``auth.client_token`` and
``auth.lease_duration`` (https://developer.hashicorp.com/vault/api-docs/auth/kubernetes, read
2026-12-28). The JWT is the pod's projected token for the Vault audience. The client token stays in
memory, is renewed by a new login before its lease ends, and is dropped when the server refuses it.

Every request goes to the configured origin. A standby that answers with a redirect is a failure.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from typing import Any, Final
from urllib.parse import quote

import httpx
from neurosphere_core.platform.ports.tokens import AccessToken
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import WorkloadIdentityError
from neurosphere_adapters_cloudauth.http import HttpAnswer, call_json
from neurosphere_adapters_cloudauth.tokens.cache import TokenCache
from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken

__all__ = ["VaultSession", "vault_path"]

_LOGIN: Final = "auth/kubernetes/login"


def vault_path(*parts: str) -> str:
    """``parts`` joined with ``/``, every segment percent-encoded, no empty or dot segment."""
    segments = [segment for part in parts for segment in part.split("/")]
    if any(segment in ("", ".", "..") for segment in segments):
        raise ValueError("not a Vault path")
    return "/".join(quote(segment, safe="") for segment in segments)


class VaultSession:
    def __init__(
        self,
        address: str,
        role: str,
        identity: ProjectedToken,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._address = address
        self._role = role
        self._identity = identity
        self._transport = transport
        self._clock = clock
        self._cache = TokenCache(clock=clock)

    def __repr__(self) -> str:
        return "VaultSession(...)"

    async def _login(self) -> AccessToken:
        jwt = await asyncio.to_thread(self._identity.read)
        answer = await call_json(
            "POST",
            f"{self._address}/v1/{_LOGIN}",
            body={"role": self._role, "jwt": jwt.token.get_secret_value()},
            transport=self._transport,
        )
        granted = answer.body.get("auth")
        token = granted.get("client_token") if isinstance(granted, dict) else None
        lease = granted.get("lease_duration") if isinstance(granted, dict) else None
        if not isinstance(token, str) or not token or not isinstance(lease, int):
            raise WorkloadIdentityError
        return AccessToken(token=SecretStr(token), expires_on=int(self._clock()) + max(lease, 0))

    async def _send(self, method: str, path: str, body: Mapping[str, Any] | None) -> HttpAnswer:
        held = await self._cache.get((self._address, self._role), self._login)
        return await call_json(
            method,
            f"{self._address}/v1/{path}",
            headers={"X-Vault-Token": held.token.get_secret_value()},
            body=body,
            transport=self._transport,
        )

    async def call(
        self, method: str, path: str, body: Mapping[str, Any] | None = None
    ) -> HttpAnswer:
        """One request; a refused token is replaced once, because it may have been revoked."""
        answer = await self._send(method, path, body)
        if answer.status == 403:
            self._cache.clear()
            answer = await self._send(method, path, body)
        return answer

    async def close(self) -> None:
        self._cache.clear()
