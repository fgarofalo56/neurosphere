"""What the ``KeyWrapper`` implementations share (``neurosphere_core.crypto``, decision GD-18).

A key reference outside the deployment's allowlist raises ``key_host_refused`` when the wrapper is
built. Unwrap uses only the configured key: a wrapped key that names another one is
``content_integrity_failed`` before any call. Everything else is ``key_wrap_unavailable``. There is
no weaker fallback and nothing is logged.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import ClassVar, Final, NoReturn

from neurosphere_core.crypto.envelope import WrappedKey
from neurosphere_core.crypto.errors import (
    CONTENT_INTEGRITY_FAILED,
    KEY_HOST_REFUSED,
    KEY_WRAP_UNAVAILABLE,
    EnvelopeError,
)

from neurosphere_adapters_cloudauth.errors import contained

__all__ = ["BINDING", "PlatformKeyWrapper", "refuse_key"]

#: Bound to every wrapped key as additional authenticated data; public.
BINDING: Final = "neurosphere/interaction-content/v1"
_DEADLINE_SECONDS: Final = 20.0
_MAX_KEY_BYTES: Final = 64


def refuse_key() -> NoReturn:
    raise EnvelopeError(KEY_HOST_REFUSED)


def _unavailable() -> EnvelopeError:
    return EnvelopeError(KEY_WRAP_UNAVAILABLE)


class PlatformKeyWrapper(ABC):
    #: Recorded in the envelope and required to match on unwrap.
    algorithm: ClassVar[str]

    def __repr__(self) -> str:
        return f"{type(self).__name__}(...)"

    @property
    @abstractmethod
    def key_id(self) -> str: ...

    @abstractmethod
    def is_own(self, recorded: str) -> bool:
        """Whether ``recorded`` is the configured key or a version of it."""

    @abstractmethod
    async def encrypt(self, data_key: bytes) -> tuple[str, bytes]:
        """``(exact key id, ciphertext)``."""

    @abstractmethod
    async def decrypt(self, value: bytes) -> bytes:
        """The data key; ``EnvelopeError(content_integrity_failed)`` when the value is refused."""

    async def _wrap(self, data_key: bytes) -> WrappedKey:
        if not isinstance(data_key, bytes) or not 0 < len(data_key) <= _MAX_KEY_BYTES:
            raise _unavailable()
        async with asyncio.timeout(_DEADLINE_SECONDS):
            key_id, value = await self.encrypt(data_key)
        if not self.is_own(key_id) or not value:
            raise _unavailable()
        return WrappedKey(key_id=key_id, algorithm=self.algorithm, value=value)

    async def _unwrap(self, wrapped: WrappedKey) -> bytes:
        if (
            wrapped.algorithm != self.algorithm
            or not self.is_own(wrapped.key_id)
            or not wrapped.value
        ):
            raise EnvelopeError(CONTENT_INTEGRITY_FAILED)
        async with asyncio.timeout(_DEADLINE_SECONDS):
            data_key = await self.decrypt(wrapped.value)
        if not 0 < len(data_key) <= _MAX_KEY_BYTES:
            raise _unavailable()
        return data_key

    async def wrap(self, data_key: bytes) -> WrappedKey:
        return await contained(self._wrap(data_key), EnvelopeError, _unavailable)

    async def unwrap(self, wrapped: WrappedKey) -> bytes:
        return await contained(self._unwrap(wrapped), EnvelopeError, _unavailable)
