"""Endpoint judge (PRP-16 round 2, item 7): a ``Judge`` over an approved chat-completions endpoint.

Non-streaming POST to an Azure OpenAI-style deployment; the rubric verdict is requested as a JSON
object and parsed strictly. The endpoint must belong to the deployment cloud (a Government judge
never calls a Commercial host and vice versa); that check runs at construction, before any
request. The payload is redacted before transmission. Identity is a caller-supplied
``TokenSource`` (managed identity), never a key. The transport is injectable so tests
replay recorded HTTP fixtures and never open a socket.

A verdict that is not valid JSON, or does not match the schema, is an abstention with a recorded
reason, never a fabricated score. HTTP errors go through the error taxonomy (``error_for_status``)
and are never scored.

Usage reaches the budget ledger through ``JudgeResponse.input_tokens`` / ``output_tokens``, taken
from the response ``usage`` block. A successful call whose usage cannot be read raises a taxonomy
error (the service then settles the full reservation); unknown cost is never zero.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any, Final

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from neurosphere_core.copilot.models.endpoints import (
    AdapterConfig,
    Cloud,
    require_endpoint,
    token_scope,
)
from neurosphere_core.copilot.models.normalize import invalid_response
from neurosphere_core.copilot.models.redaction import redact_value
from neurosphere_core.copilot.models.rest import (
    REQUEST_TIMEOUT,
    TokenSource,
    bearer_headers,
    error_for_status,
    provider_headers,
)
from neurosphere_core.errors import CapabilityUnavailableError, DependencyTransientError
from neurosphere_core.evaluation.judge import JudgeRequest, JudgeResponse

__all__ = ["EndpointJudge", "Verdict", "VerdictJudge", "judge_content"]

_log = logging.getLogger(__name__)

DEFAULT_API_VERSION: Final = "2024-10-21"
MAX_COMPLETION_TOKENS: Final = 400
_UNREADABLE_USAGE: Final = "judge response usage is missing or unreadable"

SYSTEM_PROMPT: Final = (
    "You are an evaluation judge. Score the submitted agent output against the named rubric "
    "dimension. Reply with a single JSON object and nothing else: "
    '{"abstain": false, "score": <number between 0 and 1>, "reason": "<short reason>"} '
    'or, if you cannot judge, {"abstain": true, "score": null, "reason": "<why>"}.'
)


class Verdict(BaseModel):
    """The strict schema of the judge's JSON reply."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    abstain: bool
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    reason: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _consistent(self) -> Verdict:
        if self.abstain != (self.score is None):
            raise ValueError("score must be null exactly when the judge abstains")
        return self


def judge_content(request: JudgeRequest) -> str:
    """The user message every judge sends: the rubric coordinates and the redacted payload."""
    return json.dumps(
        {
            "rubric_id": request.rubric_id,
            "rubric_version": request.rubric_version,
            "dimension": request.dimension,
            "item_id": request.item_id,
            "payload": redact_value(request.payload),
        },
        sort_keys=True,
    )


class VerdictJudge:
    """Strict verdict parsing shared by every provider's judge."""

    def __init__(self) -> None:
        self.abstention_reasons: list[str] = []

    def _abstain(self, reason: str, input_tokens: int, output_tokens: int) -> JudgeResponse:
        self.abstention_reasons.append(reason)
        _log.info("endpoint judge abstained: %s", reason)
        return JudgeResponse(
            value=None, abstained=True, input_tokens=input_tokens, output_tokens=output_tokens
        )

    def respond(self, content: str | None, input_tokens: int, output_tokens: int) -> JudgeResponse:
        """Turn the model's message text into a score, or an abstention with a reason."""
        if content is None:
            return self._abstain("response has no message content", input_tokens, output_tokens)
        try:
            verdict = Verdict.model_validate_json(content)
        except ValidationError:
            return self._abstain(
                "verdict is not valid JSON for the rubric schema", input_tokens, output_tokens
            )
        if verdict.abstain:
            self.abstention_reasons.append(verdict.reason or "judge abstained")
        return JudgeResponse(
            value=verdict.score,
            abstained=verdict.abstain,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )


class EndpointJudge(VerdictJudge):
    """Scores one request per non-streaming chat completion; implements ``Judge``.

    ``approved_endpoint`` is the Azure OpenAI shape. ``openai_compatible`` posts to
    ``<endpoint>/chat/completions`` with the model in the body and no Azure header.
    """

    def __init__(
        self,
        config: AdapterConfig,
        *,
        cloud: Cloud,
        credential: TokenSource,
        transport: httpx.AsyncBaseTransport | None = None,
        platform: str = "azure",
        approved_hosts: Sequence[str] = (),
    ) -> None:
        super().__init__()
        if config.kind == "approved_endpoint":
            model, missing = config.deployment, ("deployment_missing", "no deployment name")
        elif config.kind == "openai_compatible":
            model, missing = config.model_id, ("model_id_missing", "no model id")
        else:
            raise CapabilityUnavailableError(
                "wrong_adapter_kind", "config is not approved_endpoint or openai_compatible"
            )
        if not model:
            raise CapabilityUnavailableError(missing[0], f"{missing[1]} configured")
        self._kind = config.kind
        self._model = model
        self._endpoint = require_endpoint(
            cloud,
            config.endpoint,
            kind=config.kind,
            platform=platform,
            approved_hosts=approved_hosts,
        )
        self._scope = (
            token_scope(config, cloud) if config.kind == "approved_endpoint" else config.oauth_scope
        )
        self._api_version = config.api_version or DEFAULT_API_VERSION
        self._credential = credential
        self._transport = transport

    @property
    def url(self) -> str:
        if self._kind == "openai_compatible":
            return f"{self._endpoint}/chat/completions"
        return (
            f"{self._endpoint}/openai/deployments/{self._model}/chat/completions"
            f"?api-version={self._api_version}"
        )

    def _body(self, request: JudgeRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": judge_content(request)},
            ],
            "stream": False,
            "temperature": 0,
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
            "response_format": {"type": "json_object"},
        }
        if self._kind == "openai_compatible":
            body["model"] = self._model
        return body

    async def _headers(self, request: JudgeRequest) -> dict[str, str]:
        if self._kind == "openai_compatible":
            scopes = (self._scope,) if self._scope else ()
            return await provider_headers(self._credential, *scopes, accept="application/json")
        headers = await bearer_headers(self._credential, self._scope or "", request.item_id)
        headers["Accept"] = "application/json"
        return headers

    async def score(self, request: JudgeRequest) -> JudgeResponse:
        headers = await self._headers(request)
        async with httpx.AsyncClient(
            transport=self._transport, timeout=REQUEST_TIMEOUT, follow_redirects=False
        ) as client:
            try:
                response = await client.post(self.url, json=self._body(request), headers=headers)
            except httpx.HTTPError as exc:
                if self._kind == "approved_endpoint":
                    raise
                # ``from None``: transport errors can name the URL.
                raise DependencyTransientError(
                    f"model endpoint transport error ({type(exc).__name__})",
                    reason="model_unavailable",
                ) from None
        if response.status_code >= 400:
            raise error_for_status(response)
        try:
            doc: Any = response.json()
        except ValueError as exc:
            raise invalid_response(_UNREADABLE_USAGE) from exc
        input_tokens, output_tokens = _usage(doc)
        return self.respond(_message_content(doc), input_tokens, output_tokens)


def _usage(doc: Any) -> tuple[int, int]:
    """Token usage from a successful call; unreadable usage raises (unknown cost is never 0)."""
    usage = doc.get("usage") if isinstance(doc, dict) else None
    if not isinstance(usage, dict):
        raise invalid_response(_UNREADABLE_USAGE)
    return _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens"))  # pyright: ignore[reportUnknownMemberType]


def _count(value: object) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise invalid_response(_UNREADABLE_USAGE)


def _message_content(doc: Any) -> str | None:
    if not isinstance(doc, dict):
        return None
    choices = doc.get("choices")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    if not isinstance(choices, list) or not choices:
        return None
    first: Any = choices[0]  # pyright: ignore[reportUnknownVariableType]
    message: Any = first.get("message") if isinstance(first, dict) else None  # pyright: ignore[reportUnknownMemberType]
    content: Any = message.get("content") if isinstance(message, dict) else None  # pyright: ignore[reportUnknownMemberType]
    return content if isinstance(content, str) else None
