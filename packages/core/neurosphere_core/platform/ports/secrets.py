"""Secret reader port (same signature as the worker Protocol PRP-94 re-points here)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from pydantic import SecretStr

__all__ = ["SecretReader"]


@runtime_checkable
class SecretReader(Protocol):
    async def read(self, reference: CredentialReference) -> SecretStr:
        """Return the secret named by ``reference``; implementations never log the value."""
        ...
