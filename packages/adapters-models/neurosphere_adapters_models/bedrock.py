"""Amazon Bedrock Converse and ConverseStream adapter and judge (PRP-95 item 3).

boto3 is synchronous, so every SDK call and every stream read runs through ``asyncio.to_thread``.
The client signs with SigV4 using only the credentials object the caller injects: no AWS config
file, profile, instance metadata, ``AWS_ENDPOINT_URL*`` or ``AWS_BEARER_TOKEN_BEDROCK``. Errors
become taxonomy errors raised ``from None`` (SDK text names URLs and can echo the input), and
the SDK's debug loggers are muted while a call runs. Shapes and sources:
``docs/reference/model-providers.md``.

boto3 and botocore are imported on first use only.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Final, Protocol

import httpx
from neurosphere_core.copilot.models.endpoints import AdapterConfig, Cloud, require_endpoint
from neurosphere_core.copilot.models.normalize import (
    invalid_response,
    normalize_tool_call,
    stop_reason_for,
)
from neurosphere_core.copilot.models.protocol import AdapterDescriptor
from neurosphere_core.copilot.models.redaction import redact_request
from neurosphere_core.copilot.models.rest import error_for_status
from neurosphere_core.copilot.models.types import (
    Completed,
    ModelEvent,
    ModelRequest,
    TextDelta,
    Usage,
)
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    NeuroSphereError,
    UnauthorizedError,
)
from neurosphere_core.evaluation.endpoint_judge import (
    MAX_COMPLETION_TOKENS,
    SYSTEM_PROMPT,
    VerdictJudge,
    judge_content,
)
from neurosphere_core.evaluation.judge import JudgeRequest, JudgeResponse

__all__ = [
    "BedrockAdapter",
    "BedrockClient",
    "BedrockJudge",
    "build_converse_params",
    "create_bedrock_client",
]

CONNECT_TIMEOUT_SECONDS: Final = 10
READ_TIMEOUT_SECONDS: Final = 60

#: ConverseStream ``stopReason`` to the normalized vocabulary. ``malformed_*`` is refused.
_STOP_REASONS: Final[Mapping[str, str]] = {
    "end_turn": "end_turn",
    "stop_sequence": "end_turn",
    "tool_use": "tool_calls",
    "max_tokens": "length",
    "model_context_window_exceeded": "length",
    "guardrail_intervened": "content_filter",
    "content_filtered": "content_filter",
}

#: Error codes to the HTTP status AWS documents for them (lower-cased: stream errors are
#: camel case). 408 and 424 are model-side failures a retry can clear, so they read as 503.
_CODE_STATUS: Final[Mapping[str, int]] = {
    "validationexception": 400,
    "accessdeniedexception": 403,
    "unrecognizedclientexception": 403,
    "expiredtokenexception": 403,
    "resourcenotfoundexception": 404,
    "modeltimeoutexception": 503,
    "modelerrorexception": 503,
    "modelstreamerrorexception": 503,
    "modelnotreadyexception": 429,
    "throttlingexception": 429,
    "internalserverexception": 500,
    "serviceunavailableexception": 503,
}

_SDK_LOGGERS: Final = (
    "botocore.auth",
    "botocore.endpoint",
    "botocore.hooks",
    "botocore.httpsession",
    "botocore.parsers",
    "botocore.regions",
    "urllib3.connectionpool",
)
_IN_CALL: ContextVar[bool] = ContextVar("ns_bedrock_in_call", default=False)


class _DropInCall(logging.Filter):
    """Drops SDK records below WARNING made during a Bedrock call (they carry the body)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.WARNING or not _IN_CALL.get()


_LOG_FILTER: Final = _DropInCall()


@contextmanager
def _quiet() -> Iterator[None]:
    for name in _SDK_LOGGERS:
        logging.getLogger(name).addFilter(_LOG_FILTER)  # adding twice is a no-op
    token = _IN_CALL.set(True)
    try:
        yield
    finally:
        _IN_CALL.reset(token)


class BedrockClient(Protocol):
    """The two ``bedrock-runtime`` operations used."""

    def converse(self, **params: Any) -> Mapping[str, Any]: ...

    def converse_stream(self, **params: Any) -> Mapping[str, Any]: ...


def create_bedrock_client(*, region: str, endpoint_url: str, credentials: object) -> Any:
    """A ``bedrock-runtime`` client holding only ``credentials`` (a botocore ``Credentials``).

    Nothing is connected here. One attempt: a throttle surfaces as ``rate_limited``.
    """
    from boto3.session import Session as Boto3Session
    from botocore.config import Config
    from botocore.session import Session as BotocoreSession

    class _Injected:
        def load_credentials(self) -> object:
            return credentials

    botocore_session = BotocoreSession(
        session_vars={
            "profile": (None, None, None, None),
            "config_file": (None, None, os.devnull, None),
            "credentials_file": (None, None, os.devnull, None),
        }
    )
    botocore_session.register_component("credential_provider", _Injected())
    config = Config(
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        read_timeout=READ_TIMEOUT_SECONDS,
        retries={"mode": "standard", "total_max_attempts": 1},
        # An explicit signer stops botocore switching to a bearer token from the environment.
        signature_version="v4",
        ignore_configured_endpoint_urls=True,
    )
    return Boto3Session(botocore_session=botocore_session).client(
        "bedrock-runtime", region_name=region, endpoint_url=endpoint_url, config=config
    )


def _translate(exc: Exception) -> NeuroSphereError:
    from botocore import exceptions as boto_errors

    if isinstance(exc, boto_errors.ClientError):
        response: Mapping[str, Any] = exc.response
        meta: Mapping[str, Any] = response.get("ResponseMetadata", {})
        code = str(response.get("Error", {}).get("Code", "")).lower()
        status = _CODE_STATUS.get(code) or int(meta.get("HTTPStatusCode", 0))
        headers: Mapping[str, str] = meta.get("HTTPHeaders", {})
        retry = headers.get("retry-after")
        return error_for_status(
            httpx.Response(status or 502, headers={"retry-after": retry} if retry else {})
        )
    if isinstance(exc, boto_errors.NoCredentialsError | boto_errors.PartialCredentialsError):
        return UnauthorizedError("no usable model credentials", reason="model_auth")
    return DependencyTransientError(
        f"model endpoint transport error ({type(exc).__name__})", reason="model_unavailable"
    )


def _sdk_errors() -> tuple[type[Exception], ...]:
    from botocore import exceptions as boto_errors
    from urllib3.exceptions import HTTPError as Urllib3Error

    return (
        boto_errors.ClientError,
        boto_errors.BotoCoreError,
        Urllib3Error,
        OSError,
        TimeoutError,
    )


def build_converse_params(request: ModelRequest, model_id: str) -> dict[str, Any]:
    """Converse request parameters from an already-redacted request."""
    messages: list[dict[str, Any]] = []
    for turn in request.turns:
        blocks: list[dict[str, Any]] = []
        role = "user" if turn.role == "tool" else turn.role
        if turn.role == "tool":
            blocks.append(
                {
                    "toolResult": {
                        "toolUseId": turn.tool_call_id,
                        "content": [{"text": turn.content}],
                    }
                }
            )
        else:
            if turn.content:
                blocks.append({"text": turn.content})
            blocks.extend(
                {"toolUse": {"toolUseId": c.call_id, "name": c.tool_name, "input": c.arguments}}
                for c in turn.tool_calls
            )
        if not blocks:
            continue
        if messages and messages[-1]["role"] == role:  # results of one turn share one message
            messages[-1]["content"].extend(blocks)
        else:
            messages.append({"role": role, "content": blocks})
    params: dict[str, Any] = {
        "modelId": model_id,
        "messages": messages,
        "inferenceConfig": {"maxTokens": request.max_output_tokens},
    }
    if request.system:
        params["system"] = [{"text": request.system}]
    if request.tools:
        params["toolConfig"] = {
            "tools": [
                {
                    "toolSpec": {
                        "name": t.name,
                        **({"description": t.description} if t.description else {}),
                        "inputSchema": {"json": t.parameters},
                    }
                }
                for t in request.tools
            ]
        }
    return params


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class _Bedrock:
    def __init__(
        self,
        config: AdapterConfig,
        *,
        cloud: Cloud,
        platform: str,
        approved_hosts: Sequence[str],
        credential: object | None = None,
        client: BedrockClient | None = None,
    ) -> None:
        if config.kind != "bedrock":
            raise CapabilityUnavailableError("wrong_adapter_kind", "config is not bedrock")
        if not config.model_id:
            raise CapabilityUnavailableError("model_id_missing", "no model id configured")
        endpoint = require_endpoint(
            cloud,
            config.endpoint,
            kind="bedrock",
            platform=platform,
            approved_hosts=approved_hosts,
        )
        self._client: BedrockClient = (
            client if client is not None else _new_client(config.region, endpoint, credential)
        )
        self._model = config.model_id


def _new_client(region: str | None, endpoint: str, credential: object | None) -> BedrockClient:
    if credential is None:
        raise CapabilityUnavailableError(
            "credential_required", "workload identity credentials are required"
        )
    if not region:
        raise CapabilityUnavailableError("region_missing", "no signing region configured")
    client: BedrockClient = create_bedrock_client(
        region=region, endpoint_url=endpoint, credentials=credential
    )
    return client


class BedrockAdapter(_Bedrock):
    """Streams one ConverseStream call; implements ``ModelAdapter``."""

    @property
    def descriptor(self) -> AdapterDescriptor:
        return AdapterDescriptor(kind="bedrock", name=self._model[:256])

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        params = build_converse_params(redact_request(request), self._model)
        calls: dict[int, dict[str, str]] = {}
        finish: str | None = None
        usage = Usage()
        async for event in self._events(params):
            if "contentBlockStart" in event:
                started = event["contentBlockStart"]
                tool = started["start"].get("toolUse")
                if tool:
                    calls[int(started["contentBlockIndex"])] = {
                        "id": str(tool.get("toolUseId", "")),
                        "name": str(tool.get("name", "")),
                        "args": "",
                    }
            elif "contentBlockDelta" in event:
                block = event["contentBlockDelta"]
                delta = block["delta"]
                if delta.get("text"):
                    yield TextDelta(text=delta["text"])
                elif "toolUse" in delta:
                    slot = calls.get(int(block["contentBlockIndex"]))
                    if slot is None:
                        raise invalid_response("tool input arrived before its tool call")
                    slot["args"] += delta["toolUse"].get("input", "")
            elif "messageStop" in event:
                finish = str(event["messageStop"].get("stopReason", ""))
            elif "metadata" in event:
                reported = event["metadata"].get("usage") or {}
                usage = Usage(
                    input_tokens=_count(reported.get("inputTokens")),
                    output_tokens=_count(reported.get("outputTokens")),
                )
        if finish is None:
            raise invalid_response("stream ended without a finish reason")
        mapped = _STOP_REASONS.get(finish)
        if mapped is None:
            raise invalid_response("unrecognized finish reason")
        for index in sorted(calls):
            slot = calls[index]
            if not slot["id"] or not slot["name"]:
                raise invalid_response("tool call is missing its id or name")
            yield normalize_tool_call(slot["id"], slot["name"], slot["args"])
        yield Completed(
            stop_reason=stop_reason_for(mapped, saw_tool_calls=bool(calls)), usage=usage
        )

    async def _events(self, params: dict[str, Any]) -> AsyncIterator[Mapping[str, Any]]:
        errors = _sdk_errors()
        try:
            with _quiet():
                response = await asyncio.to_thread(self._client.converse_stream, **params)
        except errors as exc:
            raise _translate(exc) from None
        stream = response["stream"]
        iterator = iter(stream)
        try:
            while True:
                try:
                    with _quiet():
                        event = await asyncio.to_thread(next, iterator, None)
                except errors as exc:
                    raise _translate(exc) from None
                if event is None:
                    return
                yield event
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                close()


class BedrockJudge(_Bedrock, VerdictJudge):
    """Scores one request with a non-streaming Converse call; implements ``Judge``."""

    def __init__(
        self,
        config: AdapterConfig,
        *,
        cloud: Cloud,
        platform: str,
        approved_hosts: Sequence[str],
        credential: object | None = None,
        client: BedrockClient | None = None,
    ) -> None:
        _Bedrock.__init__(
            self,
            config,
            cloud=cloud,
            platform=platform,
            approved_hosts=approved_hosts,
            credential=credential,
            client=client,
        )
        VerdictJudge.__init__(self)

    async def score(self, request: JudgeRequest) -> JudgeResponse:
        try:
            with _quiet():
                response = await asyncio.to_thread(
                    self._client.converse,
                    modelId=self._model,
                    system=[{"text": SYSTEM_PROMPT}],
                    messages=[{"role": "user", "content": [{"text": judge_content(request)}]}],
                    inferenceConfig={"maxTokens": MAX_COMPLETION_TOKENS, "temperature": 0},
                )
        except _sdk_errors() as exc:
            raise _translate(exc) from None
        usage: Mapping[str, Any] = response.get("usage") or {}
        input_tokens = _count(usage.get("inputTokens"))
        output_tokens = _count(usage.get("outputTokens"))
        if input_tokens is None or output_tokens is None:  # unknown cost is never zero
            raise invalid_response("judge response usage is missing or unreadable")
        message: Mapping[str, Any] = (response.get("output") or {}).get("message") or {}
        texts = [b["text"] for b in message.get("content") or [] if "text" in b]
        return self.respond("".join(texts) if texts else None, input_tokens, output_tokens)
