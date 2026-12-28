"""A small token cache: keyed by identity and scope, refreshed before expiry, never past it."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable
from typing import Final

from neurosphere_core.errors import NeuroSphereError
from neurosphere_core.platform.ports.tokens import AccessToken

__all__ = ["TokenCache"]

MAX_ENTRIES: Final = 8
#: Google's metadata server hands out a cached token until five minutes before its end, and an RDS
#: token lives fifteen minutes: refresh from here on.
REFRESH_BEFORE_SECONDS: Final = 300
#: A token closer to its end than this is never handed out.
_MARGIN_SECONDS: Final = 30


class TokenCache:
    """The key must name everything that distinguishes two tokens (identity, scope, target)."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._entries: OrderedDict[Hashable, AccessToken] = OrderedDict()
        self._lock = asyncio.Lock()

    def __repr__(self) -> str:
        return f"TokenCache(entries={len(self._entries)})"

    def _left(self, token: AccessToken) -> float:
        return token.expires_on - self._clock()

    async def get(self, key: Hashable, fetch: Callable[[], Awaitable[AccessToken]]) -> AccessToken:
        """The cached token, or a new one. When a refresh fails, the old token is used only while
        it is still valid; after that the failure is raised."""
        async with self._lock:
            held = self._entries.get(key)
            if held is not None and self._left(held) > REFRESH_BEFORE_SECONDS:
                self._entries.move_to_end(key)
                return held
            try:
                fresh = await fetch()
            except NeuroSphereError:
                if held is not None and self._left(held) > _MARGIN_SECONDS:
                    return held
                self._entries.pop(key, None)
                raise
            self._entries[key] = fresh
            self._entries.move_to_end(key)
            while len(self._entries) > MAX_ENTRIES:
                self._entries.popitem(last=False)
            return fresh

    def clear(self) -> None:
        self._entries.clear()
