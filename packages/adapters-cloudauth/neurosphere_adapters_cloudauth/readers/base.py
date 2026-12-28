"""What the secret readers share: one time limit, one error, one check of the value."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import ClassVar, Final

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.admin.connectors.references import ParsedReference, parse_credential_reference
from neurosphere_core.errors import InvalidSchemaError
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import (
    REFERENCE_INVALID,
    SecretReaderUnavailableError,
    contained,
)

__all__ = ["MAX_SECRET_BYTES", "SingleKindReader", "usable_value"]

#: The limit of AWS Secrets Manager and Google Secret Manager; the same for the other two.
MAX_SECRET_BYTES: Final = 64 * 1024
READ_DEADLINE_SECONDS: Final = 20.0


def usable_value(value: object) -> SecretStr:
    """``value`` when it is non-empty text within the limit, wrapped so that it does not print."""
    if not isinstance(value, str) or not value or len(value.encode()) > MAX_SECRET_BYTES:
        raise SecretReaderUnavailableError
    return SecretStr(value)


class SingleKindReader(ABC):
    """``SecretReader`` for one kind. ``allowed`` decides before ``fetch`` may do anything."""

    kind: ClassVar[str]

    def __repr__(self) -> str:
        return f"{type(self).__name__}(...)"

    @abstractmethod
    def allowed(self, parsed: ParsedReference) -> bool:
        """Whether the reference belongs to this deployment. No I/O, no token."""

    @abstractmethod
    async def fetch(self, parsed: ParsedReference) -> SecretStr:
        """Read the value; any exception becomes ``credential_unavailable``."""

    def _parse(self, reference: CredentialReference) -> ParsedReference:
        if reference.kind == self.kind:
            try:
                parsed = parse_credential_reference(reference, cloud="commercial")
            except InvalidSchemaError:
                parsed = None
            if parsed is not None and self.allowed(parsed):
                return parsed
        raise SecretReaderUnavailableError(REFERENCE_INVALID)

    async def _read(self, reference: CredentialReference) -> SecretStr:
        parsed = self._parse(reference)
        async with asyncio.timeout(READ_DEADLINE_SECONDS):
            return await self.fetch(parsed)

    async def read(self, reference: CredentialReference) -> SecretStr:
        return await contained(
            self._read(reference), SecretReaderUnavailableError, SecretReaderUnavailableError
        )

    async def close(self) -> None:
        return None
