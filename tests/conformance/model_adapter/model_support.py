"""Harnesses and recordings of the portable model conformance suites. No socket is opened."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
import uuid
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
from botocore.exceptions import ClientError, EventStreamError
from neurosphere_adapters_models.bedrock import BedrockAdapter
from neurosphere_adapters_models.openai_compatible import OpenAICompatibleAdapter
from neurosphere_adapters_models.vertex import VertexAdapter
from neurosphere_core.copilot.models import AdapterConfig, ModelAdapter
from neurosphere_core.platform.ports import AccessToken
from pydantic import SecretStr

_HERE = Path(__file__).resolve().parent
FIXTURES = _HERE.parents[2] / "packages/adapters-models/tests/fixtures"
BEDROCK_HOST = "bedrock-runtime.us-east-1.amazonaws.com"
MODELS = {
    "openai_compatible": "example-org/example-model:v1",
    "vertex": "google/example-model",
    "bedrock": "anthropic.example-model-v1:0",
}
HOSTS = {
    "openai_compatible": "models.example.internal",
    "vertex": "us-central1-aiplatform.googleapis.com",
    "bedrock": BEDROCK_HOST,
}


def load_checks() -> ModuleType:
    """``checks.py`` under a name of its own: other suites have a ``checks`` module too."""
    name = "model_adapter_conformance_checks"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, _HERE / "checks.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


checks = load_checks()


def recording(scenario: str, kind: str) -> dict[str, Any]:
    return json.loads((FIXTURES / scenario / f"{kind}.json").read_text(encoding="utf-8"))


class Tokens:
    """A static ``TokenProvider``: a per-run random token."""

    def __init__(self) -> None:
        self.value = f"tok-{uuid.uuid4().hex}"
        self.scopes: list[tuple[str, ...]] = []

    async def get_token(self, *scopes: str) -> AccessToken:
        self.scopes.append(scopes)
        return AccessToken(token=SecretStr(self.value), expires_on=int(time.time()) + 3600)

    async def close(self) -> None:
        return None


def config(kind: str, **extra: Any) -> AdapterConfig:
    values: dict[str, Any] = {
        "kind": kind,
        "endpoint": f"https://{HOSTS[kind]}/v1",
        "model_id": MODELS[kind],
        "region": "us-east-1" if kind == "bedrock" else None,
    }
    return AdapterConfig(**{**values, **extra})


def sse(items: list[Any]) -> bytes:
    lines = [f"data: {i if isinstance(i, str) else json.dumps(i)}\n\n" for i in items]
    return "".join(lines).encode()


class CompatibleHarness:
    """``openai_compatible`` and ``vertex``: an httpx ``MockTransport``."""

    def __init__(self, kind: str, cls: type[OpenAICompatibleAdapter] | None = None) -> None:
        self.kind = kind
        self.cls = cls or (VertexAdapter if kind == "vertex" else OpenAICompatibleAdapter)
        self.tokens = Tokens()
        self.requests: list[httpx.Request] = []

    def build(self, transport: httpx.AsyncBaseTransport) -> OpenAICompatibleAdapter:
        return self.cls(
            config(self.kind),
            cloud="commercial",
            credential=self.tokens,
            platform="gcp" if self.kind == "vertex" else "kubernetes",
            approved_hosts=(HOSTS[self.kind],),
            transport=transport,
        )

    def adapter(self, scenario: str) -> tuple[ModelAdapter, list[dict[str, Any]]]:
        sent: list[dict[str, Any]] = []
        content = sse(recording(scenario, self.kind)["stream"])

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            sent.append(json.loads(request.content))
            return httpx.Response(200, content=content)

        return self.build(httpx.MockTransport(handler)), sent

    def failing(self, status: int, retry_after: str | None) -> ModelAdapter:
        headers = {"retry-after": retry_after} if retry_after else {}

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(status, headers=headers, content=checks.LEAK.encode())

        return self.build(httpx.MockTransport(handler))

    def garbled(self) -> ModelAdapter:
        content = sse([{"choices": [{"delta": {}, "finish_reason": "surprise"}]}, "[DONE]"])
        return self.build(httpx.MockTransport(lambda _r: httpx.Response(200, content=content)))

    def _replaying(self, *items: Any) -> ModelAdapter:
        call = {"index": 0, "id": "call_1", "function": {"name": "catalog_search"}}
        call["function"]["arguments"] = ""
        content = sse([{"choices": [{"delta": {"tool_calls": [call]}}]}, *items])
        return self.build(httpx.MockTransport(lambda _r: httpx.Response(200, content=content)))

    def truncated(self) -> ModelAdapter:
        return self._replaying()

    def errored(self) -> ModelAdapter:
        # A finish reason follows, so only the error itself can refuse the turn.
        done = {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}
        return self._replaying({"error": {"message": checks.LEAK, "code": 500}}, done, "[DONE]")

    def offered_tools(self, sent: dict[str, Any]) -> list[str]:
        return [t["function"]["name"] for t in sent.get("tools", [])]


class FakeStream:
    def __init__(self, events: list[Any]) -> None:
        self._events = events
        self.closed = False

    def __iter__(self) -> Iterator[Any]:
        for event in self._events:
            if isinstance(event, Exception):
                raise event
            yield event

    def close(self) -> None:
        self.closed = True


class FakeBedrock:
    """Returns the recorded event dictionaries in the shape boto3 documents them."""

    def __init__(
        self,
        events: list[Any] | None = None,
        *,
        raises: Exception | None = None,
        response: Mapping[str, Any] | None = None,
    ) -> None:
        self.stream = FakeStream(events or [])
        self.raises = raises
        self.response = response or {}
        self.sent: list[dict[str, Any]] = []

    def converse_stream(self, **params: Any) -> Mapping[str, Any]:
        self.sent.append(params)
        if self.raises:
            raise self.raises
        return {"stream": self.stream}

    def converse(self, **params: Any) -> Mapping[str, Any]:
        self.sent.append(params)
        if self.raises:
            raise self.raises
        return self.response


def client_error(code: str, status: int, retry_after: str | None = None) -> ClientError:
    headers = {"retry-after": retry_after} if retry_after else {}
    return ClientError(
        {  # pyright: ignore[reportArgumentType]
            "Error": {"Code": code, "Message": checks.LEAK},
            "ResponseMetadata": {"HTTPStatusCode": status, "HTTPHeaders": headers},
        },
        "ConverseStream",
    )


_CODES = {
    401: "UnauthorizedSomething",
    403: "AccessDeniedException",
    429: "ThrottlingException",
    500: "InternalServerException",
    503: "ServiceUnavailableException",
}


class BedrockHarness:
    def __init__(self, cls: type[BedrockAdapter] = BedrockAdapter) -> None:
        self.cls = cls

    def build(self, client: FakeBedrock) -> BedrockAdapter:
        return self.cls(
            config("bedrock"),
            cloud="commercial",
            platform="aws",
            approved_hosts=(BEDROCK_HOST,),
            client=client,
        )

    def adapter(self, scenario: str) -> tuple[ModelAdapter, list[dict[str, Any]]]:
        client = FakeBedrock(recording(scenario, "bedrock")["events"])
        return self.build(client), client.sent

    def failing(self, status: int, retry_after: str | None) -> ModelAdapter:
        return self.build(FakeBedrock(raises=client_error(_CODES[status], status, retry_after)))

    def garbled(self) -> ModelAdapter:
        return self.build(FakeBedrock([{"messageStop": {"stopReason": "surprise"}}]))

    def _replaying(self, *events: Any) -> ModelAdapter:
        start = {"toolUse": {"toolUseId": "call_1", "name": "catalog_search"}}
        started = {"contentBlockStart": {"start": start, "contentBlockIndex": 1}}
        return self.build(FakeBedrock([started, *events]))

    def truncated(self) -> ModelAdapter:
        return self._replaying()

    def errored(self) -> ModelAdapter:
        error = {"Error": {"Code": "internalServerException", "Message": checks.LEAK}}
        return self._replaying(EventStreamError(error, "ConverseStream"))

    def offered_tools(self, sent: dict[str, Any]) -> list[str]:
        return [t["toolSpec"]["name"] for t in sent.get("toolConfig", {}).get("tools", [])]


def captured_scenarios() -> list[str]:
    return sorted(p.name for p in FIXTURES.iterdir() if (p / "bedrock.json").is_file())
