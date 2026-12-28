"""``ReaderSet``: one ``SecretReader`` over the readers a deployment has configured.

A kind the platform does not support, or whose reader is not configured, is refused with
``credential_reference_invalid`` before anything is read. There is no fallback between kinds.
"""

from __future__ import annotations

from collections.abc import Mapping

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.ports.secrets import SecretReader
from neurosphere_core.platform.secret_refs import SECRET_KINDS
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import (
    REFERENCE_INVALID,
    SecretReaderUnavailableError,
    contained,
)

__all__ = ["ReaderSet"]


class ReaderSet:
    def __init__(self, platform: DeploymentTarget, readers: Mapping[str, SecretReader]) -> None:
        unsupported = set(readers) - SECRET_KINDS[platform]
        if unsupported:
            raise ValueError(f"{platform.value} has no {', '.join(sorted(unsupported))} secrets")
        self._readers = dict(readers)

    def __repr__(self) -> str:
        return f"ReaderSet(kinds={sorted(self._readers)})"

    @property
    def kinds(self) -> frozenset[str]:
        return frozenset(self._readers)

    async def read(self, reference: CredentialReference) -> SecretStr:
        reader = self._readers.get(reference.kind)
        if reader is None:
            raise SecretReaderUnavailableError(REFERENCE_INVALID)
        # Also for a reader of another package (Key Vault), whose error is its own.
        return await contained(
            reader.read(reference), SecretReaderUnavailableError, SecretReaderUnavailableError
        )

    async def close(self) -> None:
        for reader in self._readers.values():
            close = getattr(reader, "close", None)
            if close is not None:
                await close()
