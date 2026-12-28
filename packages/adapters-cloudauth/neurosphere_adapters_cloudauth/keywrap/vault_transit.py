"""Vault or OpenBao transit engine: ``POST /v1/<mount>/encrypt/<key>`` and ``/decrypt/<key>``.

https://developer.hashicorp.com/vault/api-docs/secret/transit (read 2026-12-28). The ciphertext is
``vault:v<n>:<base64>``; the envelope records the key version from it. ``associated_data`` needs an
AEAD key type (``aes256-gcm96``, the engine's default); another type makes every call fail.
"""

from __future__ import annotations

import base64
import re
from typing import Final

from neurosphere_core.crypto.errors import CONTENT_INTEGRITY_FAILED, EnvelopeError

from neurosphere_adapters_cloudauth.keywrap.base import BINDING, PlatformKeyWrapper, refuse_key
from neurosphere_adapters_cloudauth.vault import VaultSession, vault_path

__all__ = ["VaultTransitKeyWrapper"]

_KEY: Final = re.compile(r"[A-Za-z0-9_-]{1,64}(/[A-Za-z0-9_-]{1,64}){1,4}")
_CIPHERTEXT: Final = re.compile(rb"vault:v(?P<version>[1-9][0-9]{0,9}):[A-Za-z0-9+/]+={0,2}")
_AAD: Final = base64.b64encode(BINDING.encode()).decode("ascii")


class VaultTransitKeyWrapper(PlatformKeyWrapper):
    algorithm = "VAULT-TRANSIT-AEAD"

    def __init__(self, key: str, session: VaultSession) -> None:
        """``key`` is ``<transit mount>/<key name>`` on the session's server."""
        if _KEY.fullmatch(key) is None:
            refuse_key()
        self._mount, self._key = key.rsplit("/", 1)
        self._id = f"vault-transit:{key}"
        self._session = session

    @property
    def key_id(self) -> str:
        return self._id

    def is_own(self, recorded: str) -> bool:
        prefix = f"{self._id}:v"
        return recorded.startswith(prefix) and recorded[len(prefix) :].isdigit()

    async def encrypt(self, data_key: bytes) -> tuple[str, bytes]:
        answer = await self._session.call(
            "POST",
            vault_path(self._mount, "encrypt", self._key),
            {"plaintext": base64.b64encode(data_key).decode("ascii"), "associated_data": _AAD},
        )
        value = str(answer.body["data"]["ciphertext"]).encode("ascii")
        match = _CIPHERTEXT.fullmatch(value)
        if match is None:
            raise ValueError("not a transit ciphertext")
        return f"{self._id}:v{match['version'].decode('ascii')}", value

    async def decrypt(self, value: bytes) -> bytes:
        if _CIPHERTEXT.fullmatch(value) is None:
            raise EnvelopeError(CONTENT_INTEGRITY_FAILED)
        answer = await self._session.call(
            "POST",
            vault_path(self._mount, "decrypt", self._key),
            {"ciphertext": value.decode("ascii"), "associated_data": _AAD},
        )
        if answer.status == 400:
            raise EnvelopeError(CONTENT_INTEGRITY_FAILED)
        return base64.b64decode(answer.body["data"]["plaintext"], validate=True)

    async def close(self) -> None:
        await self._session.close()
