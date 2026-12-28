"""Conformance of the ``bedrock`` kind (PRP-95 item 3).

Replay method: a fake client returns the recorded event dictionaries in the shape boto3
documents. The recordings and the adapter's requests are validated against the service model
shipped in botocore, and a real client with a ``before-send`` hook proves the signer. No socket
is opened and no model is called.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import botocore.session
import pytest
from botocore.awsrequest import AWSResponse
from botocore.credentials import Credentials
from botocore.exceptions import EventStreamError
from botocore.validate import validate_parameters
from neurosphere_adapters_models.bedrock import (
    BedrockAdapter,
    BedrockJudge,
    create_bedrock_client,
)
from neurosphere_core.copilot.models.types import ModelRequest
from neurosphere_core.errors import (
    DependencyTransientError,
    RateLimitedError,
    UnauthorizedError,
)
from neurosphere_core.evaluation.judge import JudgeRequest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_support import (
    BEDROCK_HOST,
    BedrockHarness,
    FakeBedrock,
    captured_scenarios,
    checks,
    client_error,
    config,
    recording,
)


@pytest.mark.parametrize("name", checks.CHECKS)
async def test_conformance(name: str) -> None:
    await checks.CHECKS[name](BedrockHarness())


def _model() -> Any:
    return botocore.session.get_session().get_service_model("bedrock-runtime")


@pytest.mark.parametrize("scenario", captured_scenarios())
async def test_request_matches_the_recording_and_the_service_model(scenario: str) -> None:
    adapter, sent = BedrockHarness().adapter(scenario)
    request = checks.load_conversation(scenario).request
    assert [e async for e in adapter.stream(request)]
    assert sent[0] == recording(scenario, "bedrock")["params"]
    validate_parameters(sent[0], _model().operation_model("ConverseStream").input_shape)


@pytest.mark.parametrize("scenario", captured_scenarios())
def test_recorded_events_match_the_service_model(scenario: str) -> None:
    stream = _model().operation_model("ConverseStream").output_shape.members["stream"]
    for event in recording(scenario, "bedrock")["events"]:
        ((name, body),) = event.items()
        validate_parameters(body, stream.members[name])


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("throttlingException", RateLimitedError),
        ("internalServerException", DependencyTransientError),
        ("modelStreamErrorException", DependencyTransientError),
        ("serviceUnavailableException", DependencyTransientError),
        ("validationException", DependencyTransientError),
    ],
)
async def test_an_error_inside_the_stream_maps_and_closes(
    code: str, expected: type[Exception]
) -> None:
    error = EventStreamError(
        {"Error": {"Code": code, "Message": checks.LEAK}},
        "ConverseStream",
    )
    client = FakeBedrock([{"messageStart": {"role": "assistant"}}, error])
    adapter = BedrockHarness().build(client)
    request = checks.load_conversation("text_answer").request
    with pytest.raises(expected) as info:
        _ = [e async for e in adapter.stream(request)]
    assert checks.LEAK not in str(info.value)
    assert client.stream.closed


async def test_tool_results_of_one_turn_share_one_message() -> None:
    client = FakeBedrock(recording("text_answer", "bedrock")["events"])
    request = ModelRequest.model_validate(
        {
            "system": "s",
            "turns": [
                {"role": "user", "content": "q"},
                {
                    "role": "assistant",
                    "tool_calls": [
                        {"call_id": "a", "tool_name": "t", "arguments": {}},
                        {"call_id": "b", "tool_name": "t", "arguments": {}},
                    ],
                },
                {"role": "tool", "tool_call_id": "a", "content": "1"},
                {"role": "tool", "tool_call_id": "b", "content": "2"},
            ],
        }
    )
    _ = [e async for e in BedrockHarness().build(client).stream(request)]
    messages = client.sent[0]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert [b["toolResult"]["toolUseId"] for b in messages[2]["content"]] == ["a", "b"]


class _Hook:
    """Answers at botocore's ``before-send``, so a real signed request never reaches a socket."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status, self.body = status, body
        self.requests: list[Any] = []

    def __call__(self, request: Any, **_kwargs: Any) -> AWSResponse:
        self.requests.append(request)

        class _Raw:
            def __init__(self, body: bytes) -> None:
                self._body = body

            def stream(self) -> Any:
                yield self._body

        headers = {"content-type": "application/json"}
        return AWSResponse(request.url, self.status, headers, _Raw(self.body))


async def test_real_client_signs_with_the_injected_credentials_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "environment-bearer-canary")
    monkeypatch.setenv("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", "https://elsewhere.example")
    signing_id, signing_value = "AKIDEXAMPLECANARY", "canary" * 4
    client = create_bedrock_client(
        region="us-east-1",
        endpoint_url=f"https://{BEDROCK_HOST}",
        credentials=Credentials(signing_id, signing_value),
    )
    hook = _Hook(429, json.dumps({"message": checks.LEAK}).encode())
    client.meta.events.register("before-send.bedrock-runtime", hook)
    adapter = BedrockAdapter(
        config("bedrock"),
        cloud="commercial",
        platform="aws",
        approved_hosts=(BEDROCK_HOST,),
        client=client,
    )
    request = checks.load_conversation("text_answer").request
    with checks.captured_logs() as lines, pytest.raises(RateLimitedError):
        _ = [e async for e in adapter.stream(request)]
    (sent,) = hook.requests  # one attempt, no SDK retry
    assert sent.url.startswith(f"https://{BEDROCK_HOST}/model/")
    assert sent.url.endswith("/converse-stream")
    header = sent.headers["Authorization"]
    header = header.decode() if isinstance(header, bytes) else header
    assert header.startswith(f"AWS4-HMAC-SHA256 Credential={signing_id}/")
    logged = " ".join(lines)
    for text in (checks.LEAK, request.turns[0].content, signing_value, signing_id):
        assert text not in logged


async def test_missing_credentials_are_unauthorized() -> None:
    from botocore.exceptions import NoCredentialsError

    adapter = BedrockHarness().build(FakeBedrock(raises=NoCredentialsError()))
    request = checks.load_conversation("text_answer").request
    with pytest.raises(UnauthorizedError):
        _ = [e async for e in adapter.stream(request)]


def _judge(client: FakeBedrock) -> BedrockJudge:
    return BedrockJudge(
        config("bedrock"),
        cloud="commercial",
        platform="aws",
        approved_hosts=(BEDROCK_HOST,),
        client=client,
    )


def _judge_request() -> JudgeRequest:
    return JudgeRequest.model_validate(
        {
            "judge_config_id": "jc-1",
            "judge_config_version": "1",
            "rubric_id": "rb-1",
            "rubric_version": "1",
            "dimension": "groundedness",
            "item_id": "it-1",
            "classification": "public",
            "payload": {"output": f"mail {checks.PROMPT_CANARY}"},
        }
    )


def _reply(text: str) -> dict[str, Any]:
    return {
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        "usage": {"inputTokens": 12, "outputTokens": 4, "totalTokens": 16},
    }


async def test_judge_scores_and_redacts() -> None:
    client = FakeBedrock(response=_reply('{"abstain": false, "score": 0.5, "reason": "ok"}'))
    result = await _judge(client).score(_judge_request())
    assert (result.value, result.abstained) == (0.5, False)
    assert (result.input_tokens, result.output_tokens) == (12, 4)
    assert checks.PROMPT_CANARY not in json.dumps(client.sent[0])
    validate_parameters(client.sent[0], _model().operation_model("Converse").input_shape)


async def test_judge_abstains_on_an_invalid_verdict() -> None:
    judge = _judge(FakeBedrock(response=_reply("not json")))
    result = await judge.score(_judge_request())
    assert result.abstained and result.value is None
    assert judge.abstention_reasons


async def test_judge_refuses_unreadable_usage_and_maps_errors() -> None:
    with pytest.raises(DependencyTransientError):
        await _judge(FakeBedrock(response={"output": {}})).score(_judge_request())
    with pytest.raises(RateLimitedError):
        await _judge(FakeBedrock(raises=client_error("ThrottlingException", 429))).score(
            _judge_request()
        )
