"""Google Secret Manager: ``GET .../versions/<n>:access`` of one secret version.

https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets.versions/access
(read 2026-12-28). The host is fixed and the project must be in the allowlist. ``latest`` follows a
rotation; Google documents that it is not strongly consistent.
"""

from __future__ import annotations

import asyncio
import base64
from typing import Final

import httpx
from neurosphere_core.admin.connectors.references import GcpSecretVersionRef, ParsedReference
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.http import call_json
from neurosphere_adapters_cloudauth.readers.base import SingleKindReader, usable_value
from neurosphere_adapters_cloudauth.tokens.metadata import CLOUD_PLATFORM, GkeIdentity

__all__ = ["GcpSecretManagerReader"]

_ORIGIN: Final = "https://secretmanager.googleapis.com"


class GcpSecretManagerReader(SingleKindReader):
    kind = "gcp_secret_manager"

    def __init__(
        self,
        identity: GkeIdentity,
        *,
        projects: frozenset[str],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._identity = identity
        self._projects = projects
        self._transport = transport

    def allowed(self, parsed: ParsedReference) -> bool:
        return isinstance(parsed, GcpSecretVersionRef) and parsed.project in self._projects

    async def fetch(self, parsed: ParsedReference) -> SecretStr:
        assert isinstance(parsed, GcpSecretVersionRef)
        access = await asyncio.to_thread(self._identity.fetch, CLOUD_PLATFORM)
        # The parser admits only letters, digits, '-' and '_' here, so nothing needs encoding.
        name = f"projects/{parsed.project}/secrets/{parsed.secret}/versions/{parsed.version}"
        answer = await call_json(
            "GET",
            f"{_ORIGIN}/v1/{name}:access",
            headers={"Authorization": f"Bearer {access.token.get_secret_value()}"},
            transport=self._transport,
        )
        # Google may answer with the project number, so only the secret id can be compared.
        if f"/secrets/{parsed.secret}/versions/" not in str(answer.body.get("name", "")):
            raise ValueError("the answer is about another secret")
        payload = answer.body["payload"]["data"]
        return usable_value(base64.b64decode(payload, validate=True).decode("utf-8"))
