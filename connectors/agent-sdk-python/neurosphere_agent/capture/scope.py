"""Asks the edge whether capture is allowed for a source and domain, and caches the answer.

An answer is cached for at most its ``cache_ttl_seconds`` on a monotonic clock, counted from
before the request. A failed or malformed answer means "not allowed"; that is remembered only for
a short hold-off, so an edge that is down does not add a full timeout to every agent step.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Final

from neurosphere_agent._client import EdgeClient, capture_scope_path
from neurosphere_agent.capture.outcome import CaptureReason

__all__ = ["MAX_PART_CHARS", "Scope", "ScopeCache"]

#: ``ContentEnvelope`` limit per part.
MAX_PART_CHARS: Final = 32768
FAILURE_HOLD_OFF_SECONDS: Final = 10.0
_MAX_ENTRIES: Final = 64


@dataclass(frozen=True, slots=True)
class Scope:
    """``failure`` is a reason code when there was no usable answer (then never allowed)."""

    allowed: bool
    parts: frozenset[str] = frozenset()
    max_part_chars: int = 0
    failure: str | None = None


@dataclass(slots=True)
class _Entry:
    lock: threading.Lock = field(default_factory=threading.Lock)
    scope: Scope | None = None
    expires_at: float = 0.0


def _monotonic() -> float:
    return time.monotonic()


def _parse(answer: dict[str, Any] | None) -> tuple[Scope, int] | None:
    """The scope and its lifetime, or None when the answer is malformed."""
    if answer is None:
        return None
    allowed, ttl = answer.get("allowed"), answer.get("cache_ttl_seconds")
    # ``type(...) is int``: a JSON true must not pass as 1.
    if not isinstance(allowed, bool) or type(ttl) is not int or ttl < 0:
        return None
    if not allowed:
        return Scope(False), ttl
    parts, limit = answer.get("parts"), answer.get("max_part_chars")
    if not isinstance(parts, list) or not all(isinstance(p, str) for p in parts):
        return None
    if type(limit) is not int or limit < 1:
        return None
    return Scope(True, frozenset(parts), min(limit, MAX_PART_CHARS)), ttl


class ScopeCache:
    """Scope answers for one edge client. Thread safe: one request per key at a time."""

    def __init__(self, client: EdgeClient) -> None:
        self.client = client
        self._lock = threading.Lock()
        self._entries: dict[tuple[str | None, str], _Entry] = {}

    def get(self, source_id: str | None, domain_id: str) -> Scope:
        key = (source_id, domain_id)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                if len(self._entries) >= _MAX_ENTRIES:
                    self._entries.clear()
                entry = self._entries[key] = _Entry()
        with entry.lock:
            started = _monotonic()
            if entry.scope is not None and started < entry.expires_at:
                return entry.scope
            entry.scope = None
            answer = self._ask(source_id, domain_id)
            if isinstance(answer, str):
                entry.scope = Scope(False, failure=answer)
                entry.expires_at = _monotonic() + FAILURE_HOLD_OFF_SECONDS
            else:
                entry.scope, lifetime = answer
                entry.expires_at = started + lifetime
            return entry.scope

    def forget(self, source_id: str | None, domain_id: str) -> None:
        """Ask again next time (the edge just contradicted the cached answer)."""
        with self._lock:
            self._entries.pop((source_id, domain_id), None)

    def _ask(self, source_id: str | None, domain_id: str) -> tuple[Scope, int] | str:
        """The scope and its lifetime in seconds, or a failure reason code."""
        question = {"domain_id": domain_id}
        if source_id is not None:
            question["source_id"] = source_id
        outcome, answer = self.client.post_json(
            capture_scope_path(), json.dumps(question).encode("utf-8")
        )
        if not outcome.ok:
            return outcome.reason
        return _parse(answer) or CaptureReason.SCOPE_MALFORMED
