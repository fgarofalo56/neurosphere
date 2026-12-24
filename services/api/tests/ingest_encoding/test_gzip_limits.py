from __future__ import annotations

import gzip
import zlib
from collections.abc import AsyncIterator

import pytest
from neurosphere_api.ingest import IngestSettings
from neurosphere_api.ingest import encoding as enc
from neurosphere_api.ingest.encoding import (
    BoundedGzipDecoder,
    parse_content_encoding,
    read_gzip_limited,
)
from neurosphere_core.errors import InvalidSchemaError

from .conftest import JSON, TRACES, Harness, post, traces_body

CAP = 4096


def reason_of(exc: pytest.ExceptionInfo[InvalidSchemaError]) -> str:
    return str(exc.value.reason)


def decode(data: bytes, cap: int = CAP) -> bytes:
    decoder = BoundedGzipDecoder(cap)
    decoder.feed(data)
    return decoder.finish()


# -- unit: the decoder -------------------------------------------------------------------------


def test_decoder_roundtrip_in_small_pieces() -> None:
    payload = b"hello world " * 100
    packed = gzip.compress(payload)
    decoder = BoundedGzipDecoder(CAP)
    for i in range(0, len(packed), 7):
        decoder.feed(packed[i : i + 7])
    assert decoder.finish() == payload


def test_decoder_exactly_at_cap_is_accepted() -> None:
    payload = b"a" * CAP
    assert decode(gzip.compress(payload)) == payload


def test_decoder_one_over_cap_is_refused() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        decode(gzip.compress(b"a" * (CAP + 1)))
    assert reason_of(exc) == "body_too_large"


def test_bomb_output_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    produced: list[int] = []
    real = zlib.decompressobj

    class Spy:
        def __init__(self) -> None:
            self._inner = real(wbits=16 + zlib.MAX_WBITS)

        def decompress(self, data: bytes, max_length: int = 0) -> bytes:
            out = self._inner.decompress(data, max_length)
            produced.append(len(out))
            return out

        def __getattr__(self, name: str) -> object:
            return getattr(self._inner, name)

    monkeypatch.setattr(enc.zlib, "decompressobj", lambda wbits: Spy())
    bomb = gzip.compress(b"\0" * (50 * 1024 * 1024), compresslevel=9)
    assert len(bomb) < 100 * 1024
    with pytest.raises(InvalidSchemaError) as exc:
        decode(bomb)
    assert reason_of(exc) == "body_too_large"
    assert sum(produced) <= CAP + enc.DECOMPRESS_CHUNK
    assert max(produced) <= enc.DECOMPRESS_CHUNK


def test_decoder_malformed_stream() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        decode(b"this is not gzip at all")
    assert reason_of(exc) == "malformed_json"


def test_decoder_corrupt_checksum() -> None:
    packed = bytearray(gzip.compress(b"payload"))
    packed[-5] ^= 0xFF  # CRC32 byte
    with pytest.raises(InvalidSchemaError) as exc:
        decode(bytes(packed))
    assert reason_of(exc) == "malformed_json"


@pytest.mark.parametrize("data", [b"", gzip.compress(b"payload")[:-6]], ids=["empty", "cut"])
def test_decoder_truncated_stream(data: bytes) -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        decode(data)
    assert reason_of(exc) == "malformed_json"


def test_decoder_multi_member() -> None:
    with pytest.raises(InvalidSchemaError) as exc:
        decode(gzip.compress(b"one") + gzip.compress(b"two"))
    assert reason_of(exc) == "malformed_json"


def test_decoder_trailing_bytes_in_later_chunk() -> None:
    decoder = BoundedGzipDecoder(CAP)
    decoder.feed(gzip.compress(b"one"))
    with pytest.raises(InvalidSchemaError) as exc:
        decoder.feed(b"junk")
    assert reason_of(exc) == "malformed_json"


async def _stream(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


def test_decoder_ignores_empty_chunk_after_member() -> None:
    decoder = BoundedGzipDecoder(CAP)
    decoder.feed(gzip.compress(b"one"))
    decoder.feed(b"")
    assert decoder.finish() == b"one"


async def test_stream_compressed_cap() -> None:
    packed = gzip.compress(b"a" * 100)
    with pytest.raises(InvalidSchemaError) as exc:
        await read_gzip_limited(_stream(packed), len(packed) - 1)
    assert reason_of(exc) == "body_too_large"


async def test_stream_roundtrip() -> None:
    packed = gzip.compress(b"abc" * 10)
    result = await read_gzip_limited(_stream(packed[:5], packed[5:]), CAP)
    assert result == b"abc" * 10


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "identity"),
        ("", "identity"),
        ("Identity", "identity"),
        (" GZip ", "gzip"),
        ("gzip, gzip", None),
        ("gzip, identity", None),
        ("identity, gzip", None),
        ("deflate", None),
        ("br", None),
        ("x-gzip", None),
        ("zstd", None),
    ],
)
def test_parse_content_encoding(header: str | None, expected: str | None) -> None:
    assert parse_content_encoding(header) == expected


# -- through the router ------------------------------------------------------------------------


@pytest.mark.parametrize("header", ["gzip, gzip", "gzip, identity", "deflate", "br", "x-gzip"])
def test_unsupported_encodings_refused(harness: Harness, header: str) -> None:
    resp = post(harness, TRACES, gzip.compress(traces_body()), JSON, header)
    assert resp.status_code == 422
    assert resp.json()["reason"] == "unsupported_media_type"
    assert harness.publisher.messages == []


def test_over_cap_decompressed_refused(make_harness) -> None:
    h = make_harness(ingest=IngestSettings(max_body_bytes=2000))
    body = b'{"resourceSpans":[],"pad":"' + b"a" * 5000 + b'"}'
    packed = gzip.compress(body)
    assert len(packed) < 2000
    resp = post(h, TRACES, packed, JSON, "gzip")
    assert resp.status_code == 422
    assert resp.json()["reason"] == "body_too_large"


def test_bomb_refused_through_router(make_harness) -> None:
    h = make_harness(ingest=IngestSettings(max_body_bytes=100_000))
    resp = post(h, TRACES, gzip.compress(b"\0" * (30 * 1024 * 1024)), JSON, "gzip")
    assert resp.status_code == 422
    assert resp.json()["reason"] == "body_too_large"
    assert h.publisher.messages == []


def test_compressed_content_length_over_cap_refused(make_harness) -> None:
    h = make_harness(ingest=IngestSettings(max_body_bytes=200))
    packed = gzip.compress(bytes(range(256)) * 4)
    assert len(packed) > 200
    resp = post(h, TRACES, packed, JSON, "gzip")
    assert resp.status_code == 422
    assert resp.json()["reason"] == "body_too_large"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b"not gzip",
        lambda b: b[:-6],
        lambda b: b + gzip.compress(b"{}"),
        lambda b: b + b"junk",
        lambda b: b"",
    ],
    ids=["malformed", "truncated", "multi-member", "trailing", "empty"],
)
def test_bad_streams_refused_through_router(harness: Harness, mutate) -> None:
    resp = post(harness, TRACES, mutate(gzip.compress(traces_body())), JSON, "gzip")
    assert resp.status_code == 422
    assert resp.json()["reason"] == "malformed_json"
    assert harness.publisher.messages == []


def test_wrong_media_type_with_gzip_refused(harness: Harness) -> None:
    resp = post(harness, TRACES, gzip.compress(traces_body()), "text/plain", "gzip")
    assert resp.status_code == 422
    assert resp.json()["reason"] == "unsupported_media_type"
