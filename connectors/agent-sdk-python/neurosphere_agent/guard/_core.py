"""The guard: asks ``POST /api/v1/governance/decide``, caches answers, never raises.

One synchronous ``httpx.Client`` per guard with the guard's own timeout (the span exporter's
client keeps its 10 s budget). The producer credential is the one ``ns.init`` holds
(``NS_AGENT_INGEST_TOKEN``) and lives in a ``Secret``. Answers are cached by request (without
``request_ref``) for the server's ``cache_ttl_seconds`` on a monotonic clock, in a bounded LRU.

When the guard cannot ask (timeout, network error, 5xx, 429, any other refusal, or no
configuration) it answers from its failure mode, counts ``fail_open`` or ``fail_closed``, logs one
warning per outage, and reports the number of fail-open answers on its next successful call in
``X-NS-Guard-Fail-Open`` (then resets it).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from typing import Any, Final

import httpx

from neurosphere_agent._client import normalize_base_url
from neurosphere_agent._secret import Secret
from neurosphere_agent._state import current_runtime
from neurosphere_agent.guard.options import (
    FailureMode,
    GuardDecision,
    GuardMatch,
    GuardOptions,
)

__all__ = [
    "DECIDE_PATH",
    "FAILURE_MODE_HEADER",
    "FAIL_OPEN_HEADER",
    "Guard",
    "Reason",
    "build_request",
    "check_data_access",
    "check_model",
    "check_tool",
    "configure_guard",
    "guard_stats",
    "reset_guard",
]

_log = logging.getLogger("neurosphere_agent.guard")

DECIDE_PATH: Final = "/api/v1/governance/decide"
FAILURE_MODE_HEADER: Final = "X-NS-Guard-Failure-Mode"
FAIL_OPEN_HEADER: Final = "X-NS-Guard-Fail-Open"
SCHEMA_VERSION: Final = "1.2.0"
MAX_CACHE_TTL_SECONDS: Final = 3600
MAX_ASSETS: Final = 20
_ENV_AGENT_ID: Final = "NS_AGENT_ID"
_ENV_URL: Final = "NS_AGENT_INGEST_URL"
_ENV_TOKEN: Final = "NS_AGENT_INGEST_TOKEN"  # noqa: S105 - the variable name, not a value
_EFFECTS: Final = frozenset({"allow", "deny", "audit"})


class Reason:
    """Reason codes the guard adds itself (the server's codes pass through unchanged)."""

    UNAVAILABLE: Final = "guard_unavailable"
    NOT_CONFIGURED: Final = "guard_not_configured"
    INVALID_REQUEST: Final = "guard_request_invalid"
    TIMEOUT: Final = "guard_timeout"
    UNREACHABLE: Final = "guard_unreachable"
    RATE_LIMITED: Final = "rate_limited"
    SERVER_ERROR: Final = "guard_server_error"
    REFUSED: Final = "guard_refused"
    MALFORMED: Final = "guard_answer_malformed"


_STAT_NAMES: Final = (
    "calls",
    "cache_hits",
    "allow",
    "deny",
    "audit",
    "fail_open",
    "fail_closed",
    "outages",
)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def build_request(
    operation: str,
    agent_id: str,
    *,
    model: dict[str, Any] | None = None,
    tool_id: str | None = None,
    mcp_server_id: str | None = None,
    data_asset_ids: Sequence[str] = (),
    access: str | None = None,
    environment: str | None = None,
    request_ref: str | None = None,
) -> dict[str, Any]:
    """The ``PolicyDecisionRequest`` JSON (PRP-99) for the ``sdk`` point."""
    return {
        "schema_version": SCHEMA_VERSION,
        "decision_point": "sdk",
        "operation": operation,
        "agent_id": agent_id,
        "agent_version_id": None,
        "tool_id": tool_id,
        "mcp_server_id": mcp_server_id,
        "model": model,
        "data_asset_ids": list(data_asset_ids),
        "access": access,
        "environment": environment,
        "request_ref": request_ref,
    }


def _cache_key(request: dict[str, Any]) -> str:
    keyed = {k: v for k, v in request.items() if k != "request_ref"}
    return json.dumps(keyed, sort_keys=True, separators=(",", ":"))


def _parse_answer(document: object) -> GuardDecision | None:
    """A decision from a ``PolicyDecisionResponse`` JSON object, or None when malformed."""
    if not isinstance(document, dict):
        return None
    answer: dict[str, Any] = document  # pyright: ignore[reportUnknownVariableType]
    effect, ttl = answer.get("effect"), answer.get("cache_ttl_seconds")
    if effect not in _EFFECTS or type(ttl) is not int or ttl < 0:
        return None
    raw_matches, raw_reasons = answer.get("matches", []), answer.get("reason_codes", [])
    if not isinstance(raw_matches, list) or not isinstance(raw_reasons, list):
        return None
    matches: list[GuardMatch] = []
    for item in raw_matches:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(item, dict):
            return None
        fields: dict[str, Any] = item  # pyright: ignore[reportUnknownVariableType]
        version = fields.get("policy_version")
        texts = [_text(fields.get(k)) for k in ("policy_id", "rule_id", "rule_kind", "effect")]
        if type(version) is not int or any(t is None for t in texts):
            return None
        policy_id, rule_id, rule_kind, match_effect = (str(t) for t in texts)
        matches.append(GuardMatch(policy_id, version, rule_id, rule_kind, match_effect))
    reasons = tuple(r for r in raw_reasons if isinstance(r, str))  # pyright: ignore[reportUnknownVariableType]
    return GuardDecision(
        effect=effect,
        matches=tuple(matches),
        degraded=answer.get("degraded") is True,
        reasons=reasons,
        cache_ttl_seconds=min(ttl, MAX_CACHE_TTL_SECONDS),
    )


def _failure_reason(response: httpx.Response) -> str:
    status = response.status_code
    if status == 429:
        return Reason.RATE_LIMITED
    if status >= 500:
        return Reason.SERVER_ERROR
    return Reason.REFUSED


class Guard:
    """One guard over one deployment. Thread safe."""

    def __init__(
        self,
        options: GuardOptions | None = None,
        *,
        base_url: str | None = None,
        token: str | Secret | None = None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.options = options or GuardOptions()
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, tuple[float, GuardDecision]] = OrderedDict()
        self._stats: dict[str, int] = dict.fromkeys(_STAT_NAMES, 0)
        self._pending_fail_open = 0
        self._in_outage = False
        self._server_mode: FailureMode | None = None
        url = base_url or os.environ.get(_ENV_URL)
        raw = token if token is not None else os.environ.get(_ENV_TOKEN)
        self._token: Secret | None = (
            raw if isinstance(raw, Secret) else (Secret(raw) if raw else None)
        )
        self._http: httpx.Client | None = None
        if url and self._token:
            try:
                normalized = normalize_base_url(url)
            except ValueError:
                _log.warning("guard not configured", extra={"code": "guard_url_invalid"})
            else:
                self._http = httpx.Client(
                    base_url=normalized,
                    timeout=self.options.timeout_ms / 1000.0,
                    transport=transport,
                    follow_redirects=False,
                )

    # -- public -----------------------------------------------------------------------------

    def stats(self) -> dict[str, int]:
        with self._lock:
            out = dict(self._stats)
            out["fail_open_pending_report"] = self._pending_fail_open
            out["cached_answers"] = len(self._cache)
            return out

    def failure_mode(self) -> FailureMode:
        """The app's choice, else the server's last header, else ``fail_open``."""
        return self.options.configured_failure_mode() or self._server_mode or "fail_open"

    def decide(self, request: dict[str, Any]) -> GuardDecision:
        """Ask about ``request`` (a ``PolicyDecisionRequest`` JSON object). Never raises."""
        try:
            return self._decide(request)
        except Exception as exc:  # the guard must never cost the agent its step
            _log.warning("guard check failed", extra={"code": type(exc).__name__})
            return self._fallback(Reason.UNAVAILABLE)

    def decide_unconfigured(self) -> GuardDecision:
        """No agent id to ask about: the failure-mode answer, counted like an outage."""
        with self._lock:
            self._stats["calls"] += 1
        return self._fallback(Reason.NOT_CONFIGURED)

    def decide_invalid(self) -> GuardDecision:
        """The app's arguments cannot form a request: the failure-mode answer, not an outage
        (nothing is reported to the server for it)."""
        mode = self.failure_mode()
        with self._lock:
            self._stats["calls"] += 1
            self._stats["fail_open" if mode == "fail_open" else "fail_closed"] += 1
        if mode == "fail_open":
            return GuardDecision(
                effect="allow", degraded=True, fail_open=True, reasons=(Reason.INVALID_REQUEST,)
            )
        return GuardDecision(
            effect="deny", degraded=True, reasons=(Reason.UNAVAILABLE, Reason.INVALID_REQUEST)
        )

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    # -- internals --------------------------------------------------------------------------

    def _decide(self, request: dict[str, Any]) -> GuardDecision:
        with self._lock:
            self._stats["calls"] += 1
        if self._http is None or self._token is None:
            return self._fallback(Reason.NOT_CONFIGURED)
        key = _cache_key(request)
        cached = self._cached(key)
        if cached is not None:
            return cached
        started = self._clock()
        with self._lock:
            report = self._pending_fail_open
        headers = {
            "authorization": f"Bearer {self._token.reveal()}",
            "content-type": "application/json",
        }
        if report:
            headers[FAIL_OPEN_HEADER] = str(report)
        body = json.dumps(request, separators=(",", ":")).encode("utf-8")
        try:
            response = self._http.post(DECIDE_PATH, content=body, headers=headers)
        except httpx.TimeoutException:
            return self._fallback(Reason.TIMEOUT)
        except httpx.HTTPError:
            return self._fallback(Reason.UNREACHABLE)
        self._note_server_mode(response)
        if response.status_code != 200:
            return self._fallback(_failure_reason(response))
        try:
            decision = _parse_answer(response.json())
        except ValueError:
            decision = None
        if decision is None:
            return self._fallback(Reason.MALFORMED)
        self._recovered(report)
        self._remember(key, decision, started)
        self._count(decision.effect)
        return decision

    def _cached(self, key: str) -> GuardDecision | None:
        now = self._clock()
        with self._lock:
            hit = self._cache.get(key)
            if hit is None:
                return None
            expires_at, decision = hit
            if now >= expires_at:
                del self._cache[key]
                return None
            self._cache.move_to_end(key)
            self._stats["cache_hits"] += 1
            self._stats[decision.effect] += 1
        return GuardDecision(
            effect=decision.effect,
            matches=decision.matches,
            degraded=decision.degraded,
            reasons=decision.reasons,
            cache_ttl_seconds=decision.cache_ttl_seconds,
            cached=True,
        )

    def _remember(self, key: str, decision: GuardDecision, started: float) -> None:
        size = self.options.cache_size
        if size <= 0 or decision.cache_ttl_seconds <= 0:
            return
        with self._lock:
            self._cache[key] = (started + decision.cache_ttl_seconds, decision)
            self._cache.move_to_end(key)
            while len(self._cache) > size:
                self._cache.popitem(last=False)

    def _count(self, effect: str) -> None:
        with self._lock:
            self._stats[effect] += 1

    def _note_server_mode(self, response: httpx.Response) -> None:
        raw = response.headers.get(FAILURE_MODE_HEADER, "").strip().lower()
        if raw in ("fail_open", "fail_closed"):
            with self._lock:
                self._server_mode = "fail_open" if raw == "fail_open" else "fail_closed"

    def _recovered(self, reported: int) -> None:
        with self._lock:
            # Answers that failed open while this call was in flight stay pending.
            self._pending_fail_open = max(self._pending_fail_open - reported, 0)
            was_out, self._in_outage = self._in_outage, False
        if was_out:
            _log.info("guard reached the decision service again", extra={"code": "recovered"})

    def _fallback(self, reason: str) -> GuardDecision:
        mode = self.failure_mode()
        with self._lock:
            first = not self._in_outage
            self._in_outage = True
            if first:
                self._stats["outages"] += 1
            if mode == "fail_open":
                self._stats["fail_open"] += 1
                self._pending_fail_open += 1
            else:
                self._stats["fail_closed"] += 1
        if first:
            _log.warning(
                "guard cannot reach the decision service; answering from its failure mode",
                extra={"code": reason, "failure_mode": mode},
            )
        if mode == "fail_open":
            return GuardDecision(effect="allow", degraded=True, fail_open=True, reasons=(reason,))
        return GuardDecision(effect="deny", degraded=True, reasons=(Reason.UNAVAILABLE, reason))


# -- module-level guard ---------------------------------------------------------------------

_default_lock = threading.Lock()
_default: Guard | None = None


def configure_guard(
    options: GuardOptions | None = None,
    *,
    base_url: str | None = None,
    token: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Guard:
    """Install the guard the ``check_*`` functions use and return it.

    ``base_url`` and ``token`` default to ``NS_AGENT_INGEST_URL`` and ``NS_AGENT_INGEST_TOKEN``
    (the same deployment and producer credential as ``ns.init``). ``transport`` is for tests.
    """
    global _default
    guard = Guard(options, base_url=base_url, token=token, transport=transport)
    with _default_lock:
        previous, _default = _default, guard
    if previous is not None:
        previous.close()
    return guard


def reset_guard() -> None:
    """Drop the installed guard (its cache and counters go with it)."""
    global _default
    with _default_lock:
        previous, _default = _default, None
    if previous is not None:
        previous.close()


def _guard() -> Guard:
    global _default
    with _default_lock:
        if _default is None:
            _default = Guard()
        return _default


def guard_stats() -> dict[str, int]:
    """Counters of the installed guard: calls, cache hits, allow, deny, audit, ``fail_open``,
    ``fail_closed``, outages, fail-open answers not yet reported, and cached answers."""
    return _guard().stats()


def _agent_id(explicit: str | None, guard: Guard) -> str | None:
    if explicit:
        return explicit
    if guard.options.agent_id:
        return guard.options.agent_id
    runtime = current_runtime()
    if runtime is not None and runtime.agent_id:
        return runtime.agent_id
    return os.environ.get(_ENV_AGENT_ID) or None


def _check(operation: str, agent_id: str | None, **fields: Any) -> GuardDecision:
    guard = _guard()
    try:
        resolved = _agent_id(agent_id, guard)
        if resolved is None:
            return guard.decide_unconfigured()
        return guard.decide(build_request(operation, resolved, **fields))
    except Exception as exc:  # never raise into the agent
        _log.warning("guard check failed", extra={"code": type(exc).__name__})
        return GuardDecision(
            effect="allow", degraded=True, fail_open=True, reasons=(Reason.UNAVAILABLE,)
        )


def check_model(
    model_name: str,
    *,
    model_version: str | None = None,
    deployment_id: str | None = None,
    agent_id: str | None = None,
    environment: str | None = None,
    request_ref: str | None = None,
) -> GuardDecision:
    """Ask whether calling ``model_name`` matches a published policy at the ``sdk`` point."""
    model = {
        "model_name": model_name,
        "model_version": model_version,
        "deployment_id": deployment_id,
    }
    return _check(
        "model_call", agent_id, model=model, environment=environment, request_ref=request_ref
    )


def check_tool(
    tool_id: str | None = None,
    *,
    mcp_server_id: str | None = None,
    agent_id: str | None = None,
    environment: str | None = None,
    request_ref: str | None = None,
) -> GuardDecision:
    """Ask about a tool use (``tool_id``) or an MCP server call (``mcp_server_id`` alone)."""
    operation = "tool_invoke" if tool_id else "mcp_call"
    return _check(
        operation,
        agent_id,
        tool_id=tool_id,
        mcp_server_id=mcp_server_id,
        environment=environment,
        request_ref=request_ref,
    )


def check_data_access(
    data_asset_ids: Sequence[str],
    *,
    access: str = "read",
    agent_id: str | None = None,
    environment: str | None = None,
    request_ref: str | None = None,
) -> GuardDecision:
    """Ask about reading or writing up to 20 catalog data assets (``access``: read or write)."""
    assets = list(data_asset_ids)
    if not assets or len(assets) > MAX_ASSETS or access not in ("read", "write"):
        return _guard().decide_invalid()
    return _check(
        "data_access",
        agent_id,
        data_asset_ids=assets,
        access=access,
        environment=environment,
        request_ref=request_ref,
    )
