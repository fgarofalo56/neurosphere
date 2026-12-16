"""The one HTTP path to the ingest edge: a dedicated event-loop thread, bounded retry, reason codes.

Everything that talks to the edge (span export, ``emit_event``, ``verify_connection``) goes
through ``EdgeClient.post``. It returns an ``Outcome`` made of a status and a *reason code*; the
response body is parsed only to read the edge's ``reason`` field against a fixed allow-list and is
never stored, logged or returned. The one exception is ``EdgeClient.post_json`` (opt-in capture),
which hands a success answer's JSON object to its caller and keeps no copy. The credential lives
in a ``Secret`` and is read only to build the ``Authorization`` header for the request.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final
from urllib.parse import urlsplit

import httpx

from neurosphere_agent._secret import Secret

__all__ = [
    "EdgeClient",
    "Outcome",
    "Reason",
    "capture_scope_path",
    "events_path",
    "interactions_path",
    "normalize_base_url",
    "traces_path",
]

_log = logging.getLogger("neurosphere_agent")

ROUTE_PREFIX: Final = "/api/v1/ingest"
MAX_RETRY_AFTER_SECONDS: Final = 30.0
_BACKOFF_BASE_SECONDS: Final = 0.5
_RETRYABLE_STATUS: Final = frozenset({500, 502, 503, 504})
_LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})
# Edge reasons we recognise; anything else in a response body is ignored.
_KNOWN_EDGE_REASONS: Final = frozenset({"ingest_not_configured", "unsupported_media_type"})


class Reason:
    """Reason codes. Plain strings so they log and serialise without ceremony."""

    OK: Final = "ok"
    NOT_CONFIGURED: Final = "sdk_not_configured"
    INGEST_NOT_CONFIGURED: Final = "ingest_not_configured"
    UNAUTHORIZED: Final = "unauthorized"
    RATE_LIMITED: Final = "rate_limited"
    UNREACHABLE: Final = "unreachable"
    UNSUPPORTED_MEDIA_TYPE: Final = "unsupported_media_type"
    REJECTED: Final = "rejected"
    SERVER_ERROR: Final = "server_error"


@dataclass(frozen=True)
class Outcome:
    ok: bool
    reason: str
    status: int | None = None
    attempts: int = 1


def traces_path() -> str:
    return f"{ROUTE_PREFIX}/otlp/traces"


def events_path() -> str:
    return f"{ROUTE_PREFIX}/events"


def capture_scope_path() -> str:
    return f"{ROUTE_PREFIX}/capture-scope"


def interactions_path() -> str:
    return f"{ROUTE_PREFIX}/interactions"


def normalize_base_url(url: str) -> str:
    """Validate the edge root URL. Cleartext http is allowed for loopback only."""
    parts = urlsplit(url.strip())
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        raise ValueError("ingest_url must be an http(s) URL without credentials")
    if parts.scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise ValueError("ingest_url must use https unless it points at localhost")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def _retry_after_seconds(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after", "").strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        try:
            moment = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        seconds = (moment - datetime.now(UTC)).total_seconds()
    if math.isnan(seconds):
        return None
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def _edge_reason(response: httpx.Response) -> str | None:
    try:
        document = json.loads(response.content)
    except ValueError:
        return None
    reason = document.get("reason") if isinstance(document, dict) else None
    return reason if isinstance(reason, str) and reason in _KNOWN_EDGE_REASONS else None


def _json_object(response: httpx.Response) -> dict[str, Any] | None:
    try:
        document = json.loads(response.content)
    except (ValueError, RecursionError):
        return None
    return document if isinstance(document, dict) else None


def classify(response: httpx.Response) -> str:
    status = response.status_code
    if 200 <= status < 300:
        return Reason.OK
    edge = _edge_reason(response)
    if status == 415 or edge == Reason.UNSUPPORTED_MEDIA_TYPE:
        return Reason.UNSUPPORTED_MEDIA_TYPE
    if status in (401, 403):
        return Reason.UNAUTHORIZED
    if status == 429:
        return Reason.RATE_LIMITED
    if status == 503 and edge == Reason.INGEST_NOT_CONFIGURED:
        return Reason.INGEST_NOT_CONFIGURED
    if status >= 500:
        return Reason.SERVER_ERROR
    return Reason.REJECTED


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


class EdgeClient:
    """Posts bodies to the edge from one dedicated loop thread (one client, one loop)."""

    def __init__(
        self,
        base_url: str,
        token: Secret,
        *,
        timeout_seconds: float = 10.0,
        max_attempts: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = normalize_base_url(base_url)
        self._token = token
        self._timeout = timeout_seconds
        self._max_attempts = max(1, max_attempts)
        self._http = httpx.AsyncClient(
            transport=transport, timeout=timeout_seconds, follow_redirects=False
        )
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="ns-agent-exporter", daemon=True
        )
        self._thread.start()
        self._closed = False

    def post(
        self,
        path: str,
        body: bytes,
        content_type: str,
        *,
        retry: bool = True,
        rate_limited_only: bool = False,
    ) -> Outcome:
        """Blocking post; never raises for edge or network failures.

        ``rate_limited_only`` limits retries to a 429 answer, which the edge gives before it
        processes anything: a 5xx, a timeout or a connection error is then final.
        """
        return self._submit(
            path, body, content_type, retry=retry, rate_limited_only=rate_limited_only
        )[0]

    def post_json(self, path: str, body: bytes) -> tuple[Outcome, dict[str, Any] | None]:
        """Post JSON, retrying on 429 only, and return the 2xx answer's JSON object.

        The object is None for a failure or when the answer is not a JSON object. The body is
        never logged or kept here.
        """
        return self._submit(
            path, body, "application/json", retry=True, rate_limited_only=True, want_json=True
        )

    def _submit(
        self,
        path: str,
        body: bytes,
        content_type: str,
        *,
        retry: bool,
        rate_limited_only: bool,
        want_json: bool = False,
    ) -> tuple[Outcome, dict[str, Any] | None]:
        if self._closed:
            return Outcome(False, Reason.UNREACHABLE, attempts=0), None
        attempts = self._max_attempts if retry else 1
        request = self._post(
            path,
            body,
            content_type,
            attempts,
            rate_limited_only=rate_limited_only,
            want_json=want_json,
        )
        try:
            future = asyncio.run_coroutine_threadsafe(request, self._loop)
        except RuntimeError:
            request.close()
            return Outcome(False, Reason.UNREACHABLE, attempts=0), None
        try:
            budget = (self._timeout + MAX_RETRY_AFTER_SECONDS) * attempts
            return future.result(timeout=budget)
        except Exception:
            future.cancel()
            return Outcome(False, Reason.UNREACHABLE, attempts=attempts), None

    async def _post(
        self,
        path: str,
        body: bytes,
        content_type: str,
        attempts: int,
        *,
        rate_limited_only: bool,
        want_json: bool,
    ) -> tuple[Outcome, dict[str, Any] | None]:
        headers = {
            "content-type": content_type,
            "authorization": f"Bearer {self._token.reveal()}",
        }
        url = self._base_url + path
        last = Outcome(False, Reason.UNREACHABLE, attempts=0)
        for attempt in range(1, attempts + 1):
            delay: float | None = None
            try:
                response = await self._http.post(url, content=body, headers=headers)
            except httpx.HTTPError:
                last = Outcome(False, Reason.UNREACHABLE, attempts=attempt)
                if rate_limited_only:
                    return last, None  # the edge may have processed it
            else:
                reason = classify(response)
                last = Outcome(
                    reason == Reason.OK, reason, status=response.status_code, attempts=attempt
                )
                if reason == Reason.OK:
                    return last, _json_object(response) if want_json else None
                if reason == Reason.RATE_LIMITED:
                    delay = _retry_after_seconds(response)
                elif (
                    rate_limited_only
                    or reason != Reason.SERVER_ERROR
                    or response.status_code not in _RETRYABLE_STATUS
                ):
                    return last, None  # a retry cannot change the answer, or could duplicate it
                else:
                    delay = _retry_after_seconds(response)
            if attempt < attempts:
                await _sleep(
                    delay if delay is not None else _BACKOFF_BASE_SECONDS * 2 ** (attempt - 1)
                )
        return last, None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            asyncio.run_coroutine_threadsafe(self._http.aclose(), self._loop).result(timeout=5)
        except Exception:
            _log.warning("agent client close failed", extra={"code": "internal_error"})
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
        if not self._loop.is_closed() and not self._loop.is_running():
            self._loop.close()
