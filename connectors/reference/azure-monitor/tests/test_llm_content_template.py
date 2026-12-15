"""APIM message content (PRP-111 item 4): authorization gate, fixed KQL, reassembly, no leaks."""

from __future__ import annotations

import json
import logging
import traceback
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from neurosphere_connector.health import HealthState
from neurosphere_connector_azure_monitor import (
    APIM_LLM_CONTENT_COLUMNS,
    MAX_MESSAGE_CHARS,
    AzureMonitorConnector,
    CaptureAuthorization,
    GatewayContentResult,
    PollBounds,
    SourceKind,
    content_template,
)
from neurosphere_connector_azure_monitor.queries import MAX_ROWS, TEMPLATES
from neurosphere_core.cloud.profile import CloudName
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    ForbiddenError,
    RateLimitedError,
)
from neurosphere_core.interactions.capture import RAW_PART_CHARS

WS = "11111111-1111-1111-1111-111111111111"
START = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
END = START + timedelta(minutes=15)
_HEAD = "ApiManagementGatewayLlmLog | where "
_KEYS = "TimeGenerated, CorrelationId, SequenceNumber"
_TAIL = " | order by CorrelationId asc, SequenceNumber asc nulls last | take 10000"
PROMPT_KQL = (
    f"{_HEAD}isnotempty(tostring(RequestMessages)) | project {_KEYS}, RequestMessages{_TAIL}"
)
RESPONSE_KQL = (
    f"{_HEAD}isnotempty(tostring(ResponseMessages)) | project {_KEYS}, ResponseMessages{_TAIL}"
)
BOTH_KQL = (
    f"{_HEAD}isnotempty(tostring(RequestMessages)) or isnotempty(tostring(ResponseMessages))"
    f" | project {_KEYS}, RequestMessages, ResponseMessages{_TAIL}"
)
COLUMNS = ("TimeGenerated", "CorrelationId", "SequenceNumber", "RequestMessages")
Handler = Callable[[httpx.Request], httpx.Response]


def _auth(*parts: str, **overrides: Any) -> CaptureAuthorization:
    values: dict[str, Any] = {
        "gateway_source_id": "apim-1",
        "domain_id": "dom-1",
        "parts": frozenset(parts or ("prompt", "response")),
        "max_part_chars": 8192,
        "policy_version": 3,
        **overrides,
    }
    return CaptureAuthorization(**values)


def _answer(**overrides: Any) -> dict[str, Any]:
    return {
        "allowed": True,
        "parts": ["prompt", "response"],
        "max_part_chars": 8192,
        "capture_policy_version": 3,
        "cache_ttl_seconds": 60,
        **overrides,
    }


def _row(corr: Any, seq: Any, prompt: Any = None, response: Any = None) -> list[Any]:
    return ["2026-12-15T10:01:00Z", corr, seq, prompt, response]


def _body(rows: list[list[Any]], **extra: Any) -> dict[str, Any]:
    names = (*COLUMNS, "ResponseMessages")
    table = {"name": "PrimaryResult", "columns": [{"name": n} for n in names], "rows": rows}
    return {"tables": [table], **extra}


class _Harness:
    """Connector over a fake transport that records requests, token fetches and sleeps."""

    def __init__(self, handler: Handler, **kw: Any) -> None:
        self.requests: list[httpx.Request] = []
        self.tokens: list[str] = []
        self.sleeps: list[float] = []

        def record(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        async def token(scope: str) -> str:
            self.tokens.append(scope)
            return "fake-token-for-tests"

        async def sleeper(seconds: float) -> None:
            self.sleeps.append(seconds)

        self.connector = AzureMonitorConnector(
            token_provider=token,
            client=httpx.AsyncClient(transport=httpx.MockTransport(record)),
            bounds=PollBounds(max_attempts=2),
            sleeper=sleeper,
            **kw,
        )

    async def read(self, authorization: CaptureAuthorization | None = None) -> GatewayContentResult:
        return await self.connector.read_gateway_content(
            WS, authorization or _auth(), start=START, end=END
        )


def _serving(rows: list[list[Any]], **extra: Any) -> _Harness:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=json.dumps(_body(rows, **extra)))

    return _Harness(handler)


# --- authorization and template ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (("prompt",), PROMPT_KQL),
        (("response",), RESPONSE_KQL),
        (("prompt", "response"), BOTH_KQL),
    ],
)
def test_template_is_one_of_three_fixed_texts(parts: tuple[str, ...], expected: str) -> None:
    assert content_template(_auth(*parts)) == expected


def test_content_columns_are_the_verified_names_only() -> None:
    assert f"{_KEYS}, RequestMessages, ResponseMessages" == APIM_LLM_CONTENT_COLUMNS
    assert f"| project {APIM_LLM_CONTENT_COLUMNS} |" in content_template(_auth())


def test_template_is_unreachable_through_source_kinds() -> None:
    assert set(TEMPLATES) == set(SourceKind)
    for text in TEMPLATES.values():
        assert "RequestMessages" not in text
        assert "ResponseMessages" not in text


@pytest.mark.parametrize("value", [None, True, "prompt", {"parts": ["prompt"]}, _answer()])
def test_template_needs_a_capture_authorization(value: Any) -> None:
    with pytest.raises(TypeError, match="CaptureAuthorization"):
        content_template(value)


@pytest.mark.parametrize("hostile", ["x' | union AppTraces //", '"); drop', "{0}", "%s\n| take 1"])
def test_hostile_ids_never_reach_the_query(hostile: str) -> None:
    text = content_template(_auth(gateway_source_id=hostile, domain_id=hostile))
    assert text == BOTH_KQL


@pytest.mark.parametrize(
    "overrides",
    [
        {"gateway_source_id": ""},
        {"gateway_source_id": None},
        {"domain_id": "  "},
        {"parts": frozenset()},
        {"parts": frozenset({"tool_input"})},
        {"parts": frozenset({"prompt", "tool_input"})},
        {"parts": ["prompt"]},
        {"parts": "prompt"},
        {"max_part_chars": 0},
        {"max_part_chars": 32769},
        {"max_part_chars": True},
        {"policy_version": 0},
        {"policy_version": True},
        {"policy_version": "3"},
        {"policy_version": None},
    ],
)
def test_authorization_is_validated_on_construction(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="must"):
        _auth(**overrides)


def test_scope_answer_builds_an_authorization() -> None:
    answer = _answer(parts=["prompt", "tool_input", "system_instructions"])
    built = CaptureAuthorization.from_scope_answer(
        answer, gateway_source_id="apim-1", domain_id="dom-1"
    )
    assert built == _auth("prompt")


@pytest.mark.parametrize(
    "answer",
    [
        {},
        _answer(allowed=False),
        _answer(allowed=None),
        _answer(allowed="true"),
        _answer(allowed=1),
        _answer(parts=[]),
        _answer(parts=["tool_input"]),
    ],
)
def test_scope_answer_that_does_not_allow_gives_none(answer: dict[str, Any]) -> None:
    built = CaptureAuthorization.from_scope_answer(
        answer, gateway_source_id="apim-1", domain_id="dom-1"
    )
    assert built is None


@pytest.mark.parametrize(
    "answer",
    [
        _answer(parts="prompt"),
        _answer(parts=None),
        _answer(capture_policy_version=None),
        _answer(capture_policy_version="3"),
        _answer(max_part_chars=None),
    ],
)
def test_malformed_allowed_answer_is_refused(answer: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="must be"):
        CaptureAuthorization.from_scope_answer(
            answer, gateway_source_id="apim-1", domain_id="dom-1"
        )


# --- request ----------------------------------------------------------------------------------


async def test_request_holds_only_fixed_text_and_timespan() -> None:
    h = _serving([])
    result = await h.read(_auth(gateway_source_id="HOSTILE", domain_id="HOSTILE"))
    assert result == GatewayContentResult(items=())
    assert len(h.requests) == 1
    assert str(h.requests[0].url) == f"https://api.loganalytics.azure.com/v1/workspaces/{WS}/query"
    assert json.loads(h.requests[0].content) == {
        "query": BOTH_KQL,
        "timespan": "2026-12-15T10:00:00Z/2026-12-15T10:15:00Z",
    }


async def test_prompt_only_never_asks_for_or_returns_the_response() -> None:
    h = _serving([_row("c1", 0, "ask", "must not surface")])
    result = await h.read(_auth("prompt"))
    assert b"ResponseMessages" not in h.requests[0].content
    assert [(i.prompt, i.response) for i in result.items] == [("ask", None)]


async def test_government_is_refused_before_token_and_request_even_with_opt_in() -> None:
    h = _Harness(
        lambda _: httpx.Response(200, json=_body([])),
        cloud=CloudName.GOVERNMENT,
        allow_unverified_government=True,
    )
    with pytest.raises(CapabilityUnavailableError) as info:
        await h.read()
    assert info.value.reason == "apim_llm_content_government_unverified"
    assert h.requests == []
    assert h.tokens == []


async def test_bad_arguments_are_refused_before_any_request() -> None:
    h = _serving([])
    read = h.connector.read_gateway_content
    not_authorized: Any = _answer()
    with pytest.raises(TypeError, match="CaptureAuthorization"):
        await read(WS, not_authorized, start=START, end=END)
    with pytest.raises(ValueError, match="GUID"):
        await read("x/../../query", _auth(), start=START, end=END)
    with pytest.raises(ValueError, match="timezone-aware"):
        await read(WS, _auth(), start=START.replace(tzinfo=None), end=END)
    with pytest.raises(ValueError, match="start before end"):
        await read(WS, _auth(), start=END, end=START)
    assert h.requests == []
    assert h.tokens == []


# --- reassembly -------------------------------------------------------------------------------


async def test_shuffled_chunks_are_joined_per_correlation_id() -> None:
    h = _serving(
        [
            _row("c1", None, "-tail"),
            _row("c1", 2, '"hello"}]', "!"),
            _row("c2", 0, "other"),
            _row("c1", 0, '[{"role":"user",', None),
            _row("c1", 1, '"content":', "hi"),
            _row(None, 0, "no correlation id"),
        ]
    )
    result = await h.read()
    by_id = {i.correlation_id: i for i in result.items}
    assert set(by_id) == {"c1", "c2"}
    assert by_id["c1"].prompt == '[{"role":"user","content":"hello"}]-tail'
    assert by_id["c1"].response == "hi!"
    assert by_id["c2"].prompt == "other"
    assert by_id["c2"].response is None
    assert not result.partial


async def test_structured_values_serialise_deterministically_and_empties_are_skipped() -> None:
    h = _serving(
        [
            _row("c1", 0, [{"b": 1, "a": "é"}], []),
            _row("c1", 1, {}, {}),
            _row("c1", 2, "[]", ""),
            _row("c2", 0, "{}", None),
        ]
    )
    result = await h.read()
    assert [i.correlation_id for i in result.items] == ["c1"]
    assert result.items[0].prompt == '[{"a":"é","b":1}]'
    assert result.items[0].response is None


async def test_surrogate_pair_split_across_chunks_is_rejoined_and_strays_replaced() -> None:
    h = _serving([_row("c1", 0, "a\ud83d", "x\ud83d"), _row("c1", 1, "\ude00b", None)])
    item = (await h.read()).items[0]
    assert item.prompt == "a\U0001f600b"
    assert item.response == "x�"


def test_message_bound_matches_what_the_edge_reads() -> None:
    assert MAX_MESSAGE_CHARS == RAW_PART_CHARS


async def test_long_message_is_cut_at_the_bound_and_marked() -> None:
    half = "x" * (MAX_MESSAGE_CHARS // 2)
    h = _serving(
        [
            _row("over", 0, half, half),
            _row("over", 1, half + "y", half),
            _row("over", 2, "z", None),
        ]
    )
    item = (await h.read()).items[0]
    assert item.prompt == half + half
    assert item.prompt_truncated
    assert item.response == half + half  # exactly at the bound: complete
    assert not item.response_truncated


async def test_row_cap_omits_the_last_correlation_id() -> None:
    rows = [_row("c1", 0, "whole")] + [_row("c2", n, "p") for n in range(MAX_ROWS - 1)]
    result = await _serving(rows).read()
    assert [i.correlation_id for i in result.items] == ["c1"]
    assert result.partial
    assert result.omitted_correlations == 1


@pytest.mark.parametrize("code", ["PartialError", "SomethingElse"])
async def test_api_error_in_a_200_omits_every_exchange(code: str) -> None:
    h = _serving([_row("c1", 0, "a"), _row("c2", 0, "b")], error={"code": code})
    result = await h.read()
    assert result.items == ()
    assert result.partial
    assert result.omitted_correlations == 2


async def test_429_is_retried_then_succeeds() -> None:
    replies = [
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(200, json=_body([_row("c1", 0, "ask")])),
    ]
    h = _Harness(lambda _: replies.pop(0))
    result = await h.read()
    assert h.sleeps == [7]
    assert result.items[0].prompt == "ask"


async def test_health_and_freshness_are_untouched() -> None:
    ok = _serving([_row("c1", 0, "ask")])
    before = await ok.connector.health()
    await ok.read()
    assert (await ok.connector.health()).state is before.state
    assert (await ok.connector.freshness()).lag_ms is None
    denied = _Harness(lambda _: httpx.Response(403))
    with pytest.raises(ForbiddenError):
        await denied.read()
    assert (await denied.connector.health()).state is not HealthState.FAILING


# --- nothing leaks ----------------------------------------------------------------------------


def _raise_transport(canary: str) -> httpx.Response:
    raise httpx.RemoteProtocolError(f"illegal line: {canary}")


_FAILURES: dict[str, tuple[Callable[[str], httpx.Response], type[Exception]]] = {
    "not_json": (lambda c: httpx.Response(200, text=f'{{"tables": "{c}'), DependencyTransientError),
    "no_tables": (lambda c: httpx.Response(200, json={c: c}), DependencyTransientError),
    "body_is_a_list": (lambda c: httpx.Response(200, json=[c]), DependencyTransientError),
    "row_is_not_a_list": (
        lambda c: httpx.Response(200, json=_body([_row(c, 0, c), 7])),  # type: ignore[list-item]
        DependencyTransientError,
    ),
    "too_deep": (
        lambda c: httpx.Response(200, text=f'["{c}",' + "[" * 200_000),
        DependencyTransientError,
    ),
    "forbidden": (lambda c: httpx.Response(403, json={"error": c}), ForbiddenError),
    "throttled": (lambda c: httpx.Response(429, json={"error": c}), RateLimitedError),
    "transport": (_raise_transport, DependencyTransientError),
}


@pytest.mark.parametrize("case", sorted(_FAILURES))
async def test_canary_never_leaks_from_a_failure(
    case: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    canary = f"NSCANARY-{uuid.uuid4()}"
    reply, expected = _FAILURES[case]
    h = _Harness(lambda _: reply(canary))
    with pytest.raises(expected) as info:
        await h.read()
    error = info.value
    assert error.__cause__ is None
    assert error.__context__ is None
    # The test's own frames hold the canary; only the connector's frames are under test.
    connector_frames = [
        repr(frame.f_locals)
        for frame, _ in traceback.walk_tb(error.__traceback__)
        if "neurosphere_connector_azure_monitor" in frame.f_code.co_filename
    ]
    assert connector_frames
    assert canary not in "".join(connector_frames)
    assert canary not in f"{error!s}{error!r}{vars(error)!r}"
    assert canary not in caplog.text
    assert all(canary not in repr(vars(record)) for record in caplog.records)


@pytest.mark.parametrize("extra", [{}, {"error": {"code": "PartialError"}}])
async def test_canary_never_leaks_from_a_result(
    extra: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    canary = f"NSCANARY-{uuid.uuid4()}"
    error = {"error": {**extra["error"], "message": canary}} if extra else {}
    h = _serving([_row("c1", 0, canary, canary)], **error)
    result = await h.read()
    assert [i.prompt for i in result.items] == ([] if extra else [canary])
    assert canary not in repr(result)
    assert canary not in repr(result.items)
    assert canary not in repr(await h.connector.health())
    assert canary not in caplog.text
    assert all(canary not in repr(vars(record)) for record in caplog.records)
