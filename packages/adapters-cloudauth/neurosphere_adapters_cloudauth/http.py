"""One bounded JSON request to a fixed host: no redirects, a size limit, no logging."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Final

import httpx

from neurosphere_adapters_cloudauth.quiet import quiet

__all__ = ["TIMEOUT_SECONDS", "HttpAnswer", "call_json"]

TIMEOUT_SECONDS: Final = 10.0
#: A 64 KiB secret in base64 plus its envelope fits several times.
_MAX_BYTES: Final = 512 * 1024


class HttpAnswer:
    __slots__ = ("body", "status")

    def __init__(self, status: int, body: Mapping[str, Any]) -> None:
        self.status = status
        self.body = body

    def __repr__(self) -> str:  # the body may hold a secret
        return f"HttpAnswer(status={self.status})"


async def call_json(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    body: Mapping[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> HttpAnswer:
    """The status and, for 200, the JSON object. Any other body is not read.

    Raises whatever goes wrong: callers replace it with their one reason code.
    """
    with quiet():
        async with (
            httpx.AsyncClient(
                transport=transport, timeout=TIMEOUT_SECONDS, follow_redirects=False
            ) as client,
            client.stream(method, url, headers=headers, json=body) as response,
        ):
            if response.status_code != 200:
                return HttpAnswer(response.status_code, {})
            chunks, size = [], 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > _MAX_BYTES:
                    raise ValueError("the answer is too large")
                chunks.append(chunk)
    parsed = json.loads(b"".join(chunks))
    if not isinstance(parsed, dict):
        raise ValueError("the answer is not an object")
    return HttpAnswer(200, parsed)
