"""``S3ObjectStore`` against recorded replies: the real botocore client, no network."""

from __future__ import annotations

import asyncio
import io
import threading
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from botocore.awsrequest import AWSResponse
from botocore.credentials import CredentialResolver, Credentials
from botocore.exceptions import ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError
from neurosphere_adapters_objectstore import common
from neurosphere_adapters_objectstore.s3 import (
    READ_TIMEOUT_SECONDS,
    S3ObjectStore,
    create_s3_client,
)
from neurosphere_adapters_objectstore.settings import load_objectstore_settings
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InternalError,
    NotFoundError,
    PayloadTooLargeError,
)
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_workers.ingestion.models import QuarantineRecord
from neurosphere_workers.ingestion.reasons import QuarantineReason
from neurosphere_workers.quarantine.blob import BlobQuarantineSink


class _Raw(io.BytesIO):
    def stream(self, **_: Any) -> Iterator[bytes]:
        yield self.read()


@dataclass
class _Reply:
    status: int = 200
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict[str, str])


@dataclass
class _Sent:
    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    netloc: str


class _Wire:
    """Answers each request with the next recorded reply and keeps what was sent."""

    def __init__(self, client: Any) -> None:
        self.replies: deque[_Reply | Exception] = deque()
        self.sent: list[_Sent] = []
        client.meta.events.register("before-send.s3", self._send)

    def _send(self, request: Any, **_: Any) -> AWSResponse:
        url = urlsplit(request.url)
        headers = {
            key.lower(): value.decode() if isinstance(value, bytes) else str(value)
            for key, value in request.headers.items()
        }
        query = parse_qs(url.query)
        self.sent.append(_Sent(request.method, url.path, query, headers, url.netloc))
        reply = self.replies.popleft()
        if isinstance(reply, Exception):
            raise reply
        length = {"content-length": str(len(reply.body)), **reply.headers}
        return AWSResponse(request.url, reply.status, length, _Raw(reply.body))


def _error(status: int, code: str) -> _Reply:
    return _Reply(
        status, f"<Error><Code>{code}</Code><Message>secret-text</Message></Error>".encode()
    )


def _listing(*names: str, more: str | None = None) -> _Reply:
    items = "".join(f"<Contents><Key>{n}</Key><Size>3</Size></Contents>" for n in names)
    paging = (
        f"<IsTruncated>true</IsTruncated><NextContinuationToken>{more}</NextContinuationToken>"
        if more
        else "<IsTruncated>false</IsTruncated>"
    )
    return _Reply(200, f"<ListBucketResult>{items}{paging}</ListBucketResult>".encode())


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("botocore.endpoint.time.sleep", lambda _: None)
    monkeypatch.setattr(common, "_RETRY_PAUSE_SECONDS", 0)


def _build() -> tuple[S3ObjectStore, _Wire]:
    client = create_s3_client(load_objectstore_settings({}, env="local"), env="local")
    wire = _Wire(client)
    return S3ObjectStore(client, "bkt", page_size=2), wire


async def test_conditional_create_request_shape() -> None:
    store, wire = _build()
    wire.replies.append(_Reply())
    created = await store.put_if_absent("a/b", b"x", metadata={"sha256": "ab"})
    assert created is True
    (sent,) = wire.sent
    assert (sent.method, sent.path, sent.netloc) == ("PUT", "/bkt/a/b", "127.0.0.1:29000")
    assert sent.headers["if-none-match"] == "*"
    assert sent.headers["x-amz-meta-sha256"] == "ab"


async def test_plain_put_is_unconditional() -> None:
    store, wire = _build()
    wire.replies.append(_Reply())
    await store.put("k", b"x")
    assert "if-none-match" not in wire.sent[0].headers


@pytest.mark.parametrize("status", [409, 412])
async def test_refused_create_of_a_present_object_is_false(status: int) -> None:
    store, wire = _build()
    wire.replies.extend([_error(status, "PreconditionFailed"), _Reply()])
    created = await store.put_if_absent("k", b"x")
    assert created is False
    assert [s.method for s in wire.sent] == ["PUT", "HEAD"]


@pytest.mark.parametrize("status", [409, 412])
async def test_refused_create_of_an_absent_object_retries_conditionally(status: int) -> None:
    store, wire = _build()
    wire.replies.extend(
        [_error(status, "ConditionalRequestConflict"), _Reply(404), _listing(), _Reply()]
    )
    created = await store.put_if_absent("k", b"x")
    assert created is True
    assert [s.headers.get("if-none-match") for s in wire.sent if s.method == "PUT"] == ["*", "*"]


async def test_create_that_is_always_refused_is_transient_not_false() -> None:
    store, wire = _build()
    for _ in range(common.CREATE_ATTEMPTS):
        wire.replies.extend([_error(412, "PreconditionFailed"), _Reply(404), _listing()])
    with pytest.raises(DependencyTransientError) as caught:
        await store.put_if_absent("k", b"x")
    assert caught.value.reason == "objectstore_create_conflict"
    puts = [s for s in wire.sent if s.method == "PUT"]
    assert len(puts) == common.CREATE_ATTEMPTS
    assert all(s.headers["if-none-match"] == "*" for s in puts)


async def test_retried_unacknowledged_create_reads_as_already_present() -> None:
    """The first PUT stored the object and its reply was lost; the SDK's retry is refused."""
    store, wire = _build()
    wire.replies.extend(
        [
            ReadTimeoutError(endpoint_url="http://x"),
            _error(412, "PreconditionFailed"),
            _Reply(),
        ]
    )
    created = await store.put_if_absent("k", b"x")
    assert created is False
    assert [s.method for s in wire.sent] == ["PUT", "PUT", "HEAD"]


async def test_store_without_conditional_put_is_unavailable() -> None:
    store, wire = _build()
    wire.replies.extend([_error(501, "NotImplemented")] * 3)
    with pytest.raises(PortUnavailableError) as caught:
        await store.put_if_absent("k", b"x")
    assert caught.value.reason == "objectstore_atomic_create_unsupported"


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (_error(404, "NoSuchKey"), NotFoundError),
        (_error(404, "NoSuchBucket"), PortUnavailableError),
        (_error(403, "AccessDenied"), ForbiddenError),
        (_error(429, "SlowDown"), DependencyTransientError),
        (_error(500, "InternalError"), DependencyTransientError),
        (_error(503, "SlowDown"), DependencyTransientError),
        (_error(400, "RequestTimeout"), DependencyTransientError),
        (_error(413, "EntityTooLarge"), PayloadTooLargeError),
        (_error(400, "InvalidArgument"), InternalError),
        (EndpointConnectionError(endpoint_url="http://secret-text"), DependencyTransientError),
        (ConnectTimeoutError(endpoint_url="http://secret-text"), DependencyTransientError),
        (ReadTimeoutError(endpoint_url="http://secret-text"), DependencyTransientError),
    ],
)
async def test_error_mapping(reply: _Reply | Exception, expected: type[Exception]) -> None:
    store, wire = _build()
    wire.replies.extend([reply] * 3)
    with pytest.raises(expected) as caught:
        await store.get("k")
    assert str(caught.value).find("secret-text") == -1
    assert str(caught.value).find("bkt") == -1
    assert caught.value.__cause__ is None


async def test_get_returns_the_body() -> None:
    store, wire = _build()
    wire.replies.append(_Reply(200, b"payload"))
    assert await store.get("k") == b"payload"


async def test_head_reads_size_and_metadata() -> None:
    store, wire = _build()
    wire.replies.append(_Reply(200, headers={"content-length": "7", "x-amz-meta-reason": "bad"}))
    info = await store.head("k")
    assert info is not None
    assert (info.size, dict(info.metadata)) == (7, {"reason": "bad"})


async def test_missing_object_and_missing_bucket_differ_on_head() -> None:
    store, wire = _build()
    wire.replies.extend([_Reply(404), _listing()])
    assert await store.head("k") is None
    wire.replies.extend([_Reply(404), _error(404, "NoSuchBucket")])
    with pytest.raises(PortUnavailableError) as caught:
        await store.head("k")
    assert caught.value.reason == "objectstore_bucket_missing"


async def test_delete_swallows_a_missing_object_only() -> None:
    store, wire = _build()
    wire.replies.extend([_Reply(204), _error(404, "NoSuchKey"), _error(404, "NoSuchBucket")])
    await store.delete("k")
    await store.delete("k")
    with pytest.raises(PortUnavailableError):
        await store.delete("k")


async def test_list_pages_with_prefix_and_continuation_token() -> None:
    store, wire = _build()
    wire.replies.extend([_listing("p/a", "p/b", more="next-1"), _listing("p/c")])
    listed = [i async for i in store.list("p/", include_metadata=False)]
    assert [(i.name, i.size) for i in listed] == [("p/a", 3), ("p/b", 3), ("p/c", 3)]
    first, second = wire.sent
    assert first.query["prefix"] == ["p/"]
    assert first.query["max-keys"] == ["2"]
    assert "continuation-token" not in first.query
    assert second.query["continuation-token"] == ["next-1"]


async def test_list_with_metadata_keeps_order_skips_deleted_and_pages_lazily() -> None:
    store, wire = _build()
    wire.replies.append(_listing("p/a", "p/b", more="next-1"))
    # One HEAD in flight at a time so the recorded replies line up with the names.
    store = S3ObjectStore(store._client, "bkt", concurrency=1, page_size=2)
    wire.replies.extend([_Reply(200, headers={"x-amz-meta-sha256": "aa"}), _Reply(404), _listing()])
    listing = store.list("p/")
    first = await anext(listing)
    assert (first.name, dict(first.metadata)) == ("p/a", {"sha256": "aa"})
    assert [s.method for s in wire.sent] == ["GET", "HEAD"]  # second page not yet asked for
    wire.replies.append(_listing())
    assert [i.name async for i in listing] == []


@pytest.mark.parametrize("metadata", [{"Upper": "v"}, {"k": "é"}, {"k": "a\nb"}, {"a b": "v"}])
async def test_unsafe_metadata_is_refused_before_any_request(metadata: dict[str, str]) -> None:
    store, wire = _build()
    with pytest.raises(ValueError, match="metadata"):
        await store.put_if_absent("k", b"x", metadata=metadata)
    assert wire.sent == []


def test_timeouts_and_pool_are_explicit() -> None:
    client = create_s3_client(load_objectstore_settings({}, env="local"), env="local")
    config = client.meta.config
    assert (config.connect_timeout, config.read_timeout) == (5, READ_TIMEOUT_SECONDS)
    assert READ_TIMEOUT_SECONDS >= 30
    assert config.max_pool_connections == 16


def _hostile_ambient(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A developer machine whose AWS setup must never be consulted."""
    config = tmp_path / "config"
    config.write_text("[default]\nregion = eu-north-1\n", encoding="utf-8")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(config))
    monkeypatch.setenv("AWS_PROFILE", "no-such-profile")
    monkeypatch.setenv("AWS_ENDPOINT_URL_S3", "http://ambient.invalid")
    monkeypatch.setenv("AWS_ENDPOINT_URL", "http://ambient.invalid")
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)

    def lookup(_: CredentialResolver) -> None:
        raise AssertionError("ambient credential lookup")

    monkeypatch.setattr(CredentialResolver, "load_credentials", lookup)


async def test_local_uses_dummy_keys_and_no_ambient_setup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _hostile_ambient(monkeypatch, tmp_path)
    store, wire = _build()
    wire.replies.append(_Reply())
    await store.put("k", b"x")
    (sent,) = wire.sent
    assert sent.netloc == "127.0.0.1:29000"
    scope = sent.headers["authorization"].split("Credential=")[1].split(",")[0].split("/")
    assert (scope[0], scope[2]) == ("local", "us-east-1")


async def test_outside_local_signs_with_the_injected_credentials_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _hostile_ambient(monkeypatch, tmp_path)
    settings = load_objectstore_settings({}, env="prod")
    client = create_s3_client(settings, env="prod", credentials=Credentials("injected", "local"))
    wire = _Wire(client)
    wire.replies.append(_Reply())
    await S3ObjectStore(client, "bkt").put("k", b"x")
    (sent,) = wire.sent
    assert urlsplit(f"https://{sent.netloc}").hostname != "ambient.invalid"
    scope = sent.headers["authorization"].split("Credential=")[1].split(",")[0].split("/")
    assert scope[0] == "injected"
    assert scope[2] != "eu-north-1"


def test_outside_local_without_credentials_is_refused() -> None:
    settings = load_objectstore_settings({}, env="prod")
    with pytest.raises(PortUnavailableError) as caught:
        create_s3_client(settings, env="prod")
    assert caught.value.reason == "objectstore_auth_unconfigured"


#: Customer ids the pipeline passes on from a rejected message (at most 256 characters) that the
#: sink keeps as metadata.
_UNTRUSTED_IDS = [
    " acme",
    "acme ",
    "  acme  ",
    " ",
    " " * 255 + "x",
    "x" * 256,
    "a    b",
    "".join(chr(code) for code in range(32, 127)),
    "=?utf-8?q?abc?=",
]


def _rejected_record(customer_id: str) -> QuarantineRecord:
    now = datetime.now(UTC)
    return QuarantineRecord(
        doc_id="0" * 64,
        reason=QuarantineReason.INVALID_WIRE,
        attempts=1,
        partition_id="0",
        offset="7",
        sequence_number=7,
        enqueued_time=now,
        quarantined_at=now,
        customer_id=customer_id,
        payload={"bad": 1},
    )


@pytest.mark.parametrize("customer_id", _UNTRUSTED_IDS)
async def test_quarantine_sink_metadata_is_stored_trimmed(customer_id: str) -> None:
    store, wire = _build()
    wire.replies.append(_Reply())
    await BlobQuarantineSink(store).write(_rejected_record(customer_id))
    (sent,) = wire.sent
    assert sent.headers["x-amz-meta-customer_id"] == customer_id.strip()


async def test_a_call_leaves_the_event_loop_running() -> None:
    client = create_s3_client(load_objectstore_settings({}, env="local"), env="local")
    released = threading.Event()
    seen: list[bool] = []

    def slow(request: Any, **_: Any) -> AWSResponse:
        seen.append(released.wait(2))  # only another task on the loop can release it
        return AWSResponse(request.url, 200, {"content-length": "0"}, _Raw())

    client.meta.events.register("before-send.s3", slow)

    async def release() -> None:
        released.set()

    await asyncio.gather(S3ObjectStore(client, "bkt").put("k", b"x"), release())
    assert seen == [True]


async def test_calls_in_flight_are_bounded() -> None:
    client = create_s3_client(load_objectstore_settings({}, env="local"), env="local")
    lock = threading.Lock()
    flying: list[int] = [0]
    peaks: list[int] = []

    def slow(request: Any, **_: Any) -> AWSResponse:
        with lock:
            flying[0] += 1
            peaks.append(flying[0])
        threading.Event().wait(0.05)  # time.sleep is patched out above
        with lock:
            flying[0] -= 1
        return AWSResponse(request.url, 200, {"content-length": "0"}, _Raw())

    client.meta.events.register("before-send.s3", slow)
    store = S3ObjectStore(client, "bkt", concurrency=2)
    await asyncio.gather(*(store.put(f"k{number}", b"x") for number in range(6)))
    assert len(peaks) == 6
    assert max(peaks) <= 2
