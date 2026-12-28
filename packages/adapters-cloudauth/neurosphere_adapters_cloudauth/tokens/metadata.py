"""Access tokens of the deployment's Google service account from the GKE metadata server.

``GET /computeMetadata/v1/instance/service-accounts/default/token`` with ``Metadata-Flavor:
Google`` answers ``{"access_token", "expires_in", "token_type"}``
(https://docs.cloud.google.com/compute/docs/access/authenticate-workloads, read 2026-12-28).

The host is fixed; ``GCE_METADATA_HOST``, application default credentials and key files are never
consulted, and no proxy is used, because the answer travels in clear text inside the node. On a
node without Workload Identity Federation the same address answers with the node's service account,
which the operator did not configure. So the account's email is compared with
``NS_WORKLOAD_IDENTITY_SUBJECT`` first, and any other identity is refused.

The ``scopes`` query parameter is the one ``google-auth`` sends (``compute_engine._metadata``); the
metadata documentation does not list it, so a narrower scope is requested but not proven
(UNVERIFIED).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any, Final

import httpx
from neurosphere_core.platform.ports.tokens import AccessToken
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import WorkloadIdentityError
from neurosphere_adapters_cloudauth.quiet import quiet

__all__ = ["CLOUD_PLATFORM", "SQL_LOGIN", "GkeIdentity"]

CLOUD_PLATFORM: Final = "https://www.googleapis.com/auth/cloud-platform"
SQL_LOGIN: Final = "https://www.googleapis.com/auth/sqlservice.login"

_BASE: Final = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default"
)
_HEADERS: Final = {"Metadata-Flavor": "Google"}
_SCOPE: Final = re.compile(r"https://www\.googleapis\.com/auth/[a-z0-9._-]{1,64}")
_TOKEN: Final = re.compile(r"[!-~]{1,16384}")
_TIMEOUT_SECONDS: Final = 5.0
_LONGEST_SECONDS: Final = 12 * 3600


class GkeIdentity:
    """Fetches; holds no token. ``fetch`` blocks: call it in a worker thread."""

    def __init__(
        self,
        subject: str,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.subject = subject
        self._transport = transport
        self._clock = clock

    def __repr__(self) -> str:
        return "GkeIdentity(...)"

    def _get(self, client: httpx.Client, path: str, params: dict[str, str]) -> httpx.Response:
        response = client.get(f"{_BASE}/{path}", params=params, headers=_HEADERS)
        if response.status_code != 200 or response.headers.get("metadata-flavor") != "Google":
            raise ValueError("not an answer of the metadata server")
        return response

    def _fetch(self, scopes: tuple[str, ...]) -> AccessToken:
        with httpx.Client(
            transport=self._transport,
            timeout=_TIMEOUT_SECONDS,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            if self._get(client, "email", {}).text.strip() != self.subject:
                raise ValueError("another service account")
            asked = self._clock()
            body: Any = self._get(client, "token", {"scopes": ",".join(scopes)}).json()
        token, lifetime = body["access_token"], body["expires_in"]
        if not isinstance(token, str) or _TOKEN.fullmatch(token) is None:
            raise ValueError("no token")
        if isinstance(lifetime, bool) or not isinstance(lifetime, int):
            raise ValueError("no lifetime")
        if not 0 < lifetime <= _LONGEST_SECONDS or body.get("token_type") != "Bearer":
            raise ValueError("implausible token")
        return AccessToken(token=SecretStr(token), expires_on=int(asked) + lifetime)

    def fetch(self, *scopes: str) -> AccessToken:
        """A token for ``scopes`` (at least one Google OAuth scope URL)."""
        usable = bool(scopes) and all(_SCOPE.fullmatch(scope) for scope in scopes)
        if usable:
            try:
                with quiet():
                    return self._fetch(scopes)
            except Exception:  # noqa: S110
                # Raised below, so that no transport error is on the chain.
                pass
        raise WorkloadIdentityError
