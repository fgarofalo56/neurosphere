"""Vault or OpenBao KV version 2: ``GET /v1/<mount>/data/<path>``, one field of the latest version.

https://developer.hashicorp.com/vault/api-docs/secret/kv/kv-v2 (read 2026-12-21). The mount must be
the configured one and the path must lie under the configured prefix.
"""

from __future__ import annotations

from neurosphere_core.admin.connectors.references import ParsedReference, VaultKvRef
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.readers.base import SingleKindReader, usable_value
from neurosphere_adapters_cloudauth.vault import VaultSession, vault_path

__all__ = ["VaultKvReader"]


class VaultKvReader(SingleKindReader):
    kind = "vault_kv"

    def __init__(self, session: VaultSession, *, mount: str, path_prefix: str) -> None:
        self._session = session
        self._mount = mount
        self._prefix = path_prefix

    def allowed(self, parsed: ParsedReference) -> bool:
        return (
            isinstance(parsed, VaultKvRef)
            and parsed.mount == self._mount
            and (parsed.path == self._prefix or parsed.path.startswith(f"{self._prefix}/"))
        )

    async def fetch(self, parsed: ParsedReference) -> SecretStr:
        assert isinstance(parsed, VaultKvRef)
        answer = await self._session.call("GET", vault_path(parsed.mount, "data", parsed.path))
        return usable_value(answer.body["data"]["data"][parsed.key])

    async def close(self) -> None:
        await self._session.close()
