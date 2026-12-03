"""Request body ``Content-Encoding`` handling for the ingest edge: identity and bounded gzip.

Gzip is decoded incrementally with a hard output cap (``zlib.decompressobj`` with ``max_length``),
never with ``gzip.decompress``, so a decompression bomb produces at most ``max_bytes + 1`` bytes
before it is refused. The compressed input has its own cap (``Content-Length`` is the compressed
size). Malformed, truncated, multi-member and trailing-byte streams are refused as
``MALFORMED_JSON`` (the closest existing code for an undecodable body); an over-cap output or input
is ``BODY_TOO_LARGE``, as for an oversized identity body.
"""

from __future__ import annotations

import zlib
from collections.abc import AsyncIterator

from neurosphere_core.errors import InvalidSchemaError

from neurosphere_api.ingest.reasons import ReasonCode

IDENTITY = "identity"
GZIP = "gzip"
#: Upper bound on the output produced by one ``decompress`` call.
DECOMPRESS_CHUNK = 64 * 1024


def parse_content_encoding(header: str | None) -> str | None:
    """Return ``identity`` or ``gzip`` for a supported header value, else ``None``.

    Case-insensitive and whitespace-trimmed; a list (``gzip, identity``), ``x-gzip``, ``deflate``
    and ``br`` are all unsupported.
    """
    value = (header or "").strip().lower()
    if value in ("", IDENTITY):
        return IDENTITY
    if value == GZIP:
        return GZIP
    return None


def _too_large(max_bytes: int) -> InvalidSchemaError:
    return InvalidSchemaError(
        f"Request body exceeds {max_bytes} bytes.", reason=ReasonCode.BODY_TOO_LARGE
    )


def _malformed(detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(
        f"Request body is not a valid gzip stream: {detail}.", reason=ReasonCode.MALFORMED_JSON
    )


class BoundedGzipDecoder:
    """Incremental single-member gzip decoder whose total output never exceeds ``max_bytes``."""

    def __init__(self, max_bytes: int) -> None:
        self._max = max_bytes
        self._zlib = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
        self._out: list[bytes] = []
        self._total = 0

    def feed(self, data: bytes) -> None:
        if not data:  # the ASGI stream ends with an empty chunk
            return
        if self._zlib.eof:
            raise _malformed("trailing bytes after the gzip member")
        pending = data
        while pending:
            room = self._max - self._total + 1  # one byte past the cap proves it is exceeded
            try:
                out = self._zlib.decompress(pending, min(DECOMPRESS_CHUNK, room))
            except zlib.error:
                raise _malformed("corrupt stream") from None
            self._total += len(out)
            if self._total > self._max:
                raise _too_large(self._max)
            if out:
                self._out.append(out)
            if self._zlib.eof:
                if self._zlib.unused_data:
                    raise _malformed("trailing bytes after the gzip member")
                return
            pending = self._zlib.unconsumed_tail

    def finish(self) -> bytes:
        if not self._zlib.eof:
            raise _malformed("truncated stream")
        return b"".join(self._out)


async def read_gzip_limited(stream: AsyncIterator[bytes], max_bytes: int) -> bytes:
    """Decode a gzip request stream; compressed and decompressed sizes are each capped."""
    decoder = BoundedGzipDecoder(max_bytes)
    compressed = 0
    async for chunk in stream:
        compressed += len(chunk)
        if compressed > max_bytes:
            raise _too_large(max_bytes)
        decoder.feed(chunk)
    return decoder.finish()
