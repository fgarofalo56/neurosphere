"""Google Cloud KMS ``encrypt`` and ``decrypt`` over REST with one symmetric CryptoKey.

https://docs.cloud.google.com/kms/docs/reference/rest/v1/projects.locations.keyRings.cryptoKeys/encrypt
and ``.../decrypt`` (read 2026-12-28). Encrypt answers with the key version it used, which the
envelope records; decrypt names the key and the service picks the version. Status 400 on decrypt
is read as a refused ciphertext; the page lists no error codes (UNVERIFIED).
"""

from __future__ import annotations

import asyncio
import base64
import re
from typing import Any, Final

import httpx
from neurosphere_core.crypto.errors import CONTENT_INTEGRITY_FAILED, EnvelopeError

from neurosphere_adapters_cloudauth.http import HttpAnswer, call_json
from neurosphere_adapters_cloudauth.keywrap.base import BINDING, PlatformKeyWrapper, refuse_key
from neurosphere_adapters_cloudauth.regions import GOOGLE_KEY_LOCATIONS
from neurosphere_adapters_cloudauth.tokens.metadata import CLOUD_PLATFORM, GkeIdentity

__all__ = ["GoogleKmsKeyWrapper"]

_ORIGIN: Final = "https://cloudkms.googleapis.com"
_KEY_NAME: Final = re.compile(
    r"projects/(?P<project>[a-z][a-z0-9-]{4,28}[a-z0-9])/locations/(?P<location>[a-z0-9-]{1,32})"
    r"/keyRings/[A-Za-z0-9_-]{1,63}/cryptoKeys/[A-Za-z0-9_-]{1,63}"
)
_VERSION: Final = re.compile(r"/cryptoKeyVersions/[1-9][0-9]{0,18}")


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


class GoogleKmsKeyWrapper(PlatformKeyWrapper):
    algorithm = "GOOGLE-KMS-SYMMETRIC"

    def __init__(
        self,
        key_name: str,
        identity: GkeIdentity,
        *,
        projects: frozenset[str],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        match = _KEY_NAME.fullmatch(key_name)
        if (
            match is None
            or match["project"] not in projects
            or match["location"] not in GOOGLE_KEY_LOCATIONS
        ):
            refuse_key()
        self._name = key_name
        self._identity = identity
        self._transport = transport

    @property
    def key_id(self) -> str:
        return self._name

    def is_own(self, recorded: str) -> bool:
        if not recorded.startswith(self._name):
            return False
        rest = recorded[len(self._name) :]
        return rest == "" or _VERSION.fullmatch(rest) is not None

    async def _call(self, operation: str, body: dict[str, Any]) -> HttpAnswer:
        access = await asyncio.to_thread(self._identity.fetch, CLOUD_PLATFORM)
        return await call_json(
            "POST",
            f"{_ORIGIN}/v1/{self._name}:{operation}",
            headers={"Authorization": f"Bearer {access.token.get_secret_value()}"},
            body={**body, "additionalAuthenticatedData": _b64(BINDING.encode())},
            transport=self._transport,
        )

    async def encrypt(self, data_key: bytes) -> tuple[str, bytes]:
        answer = await self._call("encrypt", {"plaintext": _b64(data_key)})
        value = base64.b64decode(answer.body["ciphertext"], validate=True)
        return str(answer.body["name"]), value

    async def decrypt(self, value: bytes) -> bytes:
        answer = await self._call("decrypt", {"ciphertext": _b64(value)})
        if answer.status == 400:
            raise EnvelopeError(CONTENT_INTEGRITY_FAILED)
        return base64.b64decode(answer.body["plaintext"], validate=True)
