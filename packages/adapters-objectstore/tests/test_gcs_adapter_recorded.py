"""``GcsObjectStore`` against recorded replies: the real client over a fake HTTP adapter."""

from __future__ import annotations

import asyncio
import io
import json
import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
import requests
from google.auth.credentials import AnonymousCredentials
from google.cloud.storage.retry import DEFAULT_RETRY
from neurosphere_adapters_objectstore import common, gcs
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
from requests.adapters import BaseAdapter


@dataclass
class _Reply:
    status: int = 200
    body: bytes = b"{}"


@dataclass
class _Sent:
    method: str
    path: str
    query: dict[str, list[str]]
    body: bytes


class _Raw(io.BytesIO):
    """What a download reads: a body that also has headers."""

    headers: ClassVar[dict[str, str]] = {}


class _Wire(BaseAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.replies: deque[_Reply | Exception] = deque()
        self.sent: list[_Sent] = []

    def send(self, request: Any, *args: Any, **kwargs: Any) -> requests.Response:
        url = urlsplit(request.url)
        body = request.body or b""
        raw = body if isinstance(body, bytes) else str(body).encode()
        self.sent.append(_Sent(request.method, unquote(url.path), parse_qs(url.query), raw))
        reply = self.replies.popleft()
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        response.status_code = reply.status
        response.headers["content-type"] = "application/json"
        response.headers["content-length"] = str(len(reply.body))
        response.raw = _Raw(reply.body)
        response.request = request
        response.url = request.url
        return response

    def close(self) -> None:
        return None


def _object(name: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "bucket": "bkt", "size": "3", **extra}


def _json(document: dict[str, Any]) -> _Reply:
    return _Reply(200, json.dumps(document).encode())


_MISSING = _Reply(404)


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gcs, "_RETRY", DEFAULT_RETRY.with_predicate(lambda _: False))
    monkeypatch.setattr(common, "_RETRY_PAUSE_SECONDS", 0)


def _build() -> tuple[gcs.GcsObjectStore, _Wire]:
    wire = _Wire()
    session = requests.Session()
    session.mount("http://", wire)
    settings = load_objectstore_settings({}, env="local")
    client = gcs.create_gcs_client(settings, env="local", http=session)
    return gcs.GcsObjectStore(client, "bkt", page_size=2), wire


async def test_conditional_create_request_shape() -> None:
    store, wire = _build()
    wire.replies.append(_json(_object("a/b")))
    created = await store.put_if_absent("a/b", b"x", metadata={"sha256": "ab"})
    assert created is True
    (sent,) = wire.sent
    assert (sent.method, sent.path) == ("POST", "/upload/storage/v1/b/bkt/o")
    assert sent.query["ifGenerationMatch"] == ["0"]
    assert b'"sha256": "ab"' in sent.body


async def test_plain_put_is_unconditional() -> None:
    store, wire = _build()
    wire.replies.append(_json(_object("k")))
    await store.put("k", b"x")
    assert "ifGenerationMatch" not in wire.sent[0].query


@pytest.mark.parametrize("status", [409, 412])
async def test_refused_create_of_a_present_object_is_false(status: int) -> None:
    store, wire = _build()
    wire.replies.extend([_Reply(status), _json(_object("k"))])
    created = await store.put_if_absent("k", b"x")
    assert created is False


async def test_refused_create_of_an_absent_object_retries_conditionally() -> None:
    store, wire = _build()
    wire.replies.extend([_Reply(412), _MISSING, _json({}), _json(_object("k"))])
    created = await store.put_if_absent("k", b"x")
    assert created is True
    uploads = [s for s in wire.sent if s.method == "POST"]
    assert [s.query["ifGenerationMatch"] for s in uploads] == [["0"], ["0"]]


async def test_create_that_is_always_refused_is_transient_not_false() -> None:
    store, wire = _build()
    for _ in range(common.CREATE_ATTEMPTS):
        wire.replies.extend([_Reply(412), _MISSING, _json({})])
    with pytest.raises(DependencyTransientError) as caught:
        await store.put_if_absent("k", b"x")
    assert caught.value.reason == "objectstore_create_conflict"


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (_Reply(403), ForbiddenError),
        (_Reply(401), ForbiddenError),
        (_Reply(429), DependencyTransientError),
        (_Reply(500), DependencyTransientError),
        (_Reply(503), DependencyTransientError),
        (_Reply(413), PayloadTooLargeError),
        (_Reply(400), InternalError),
        (requests.ConnectionError("secret-text"), DependencyTransientError),
        (requests.ReadTimeout("secret-text"), DependencyTransientError),
    ],
)
async def test_error_mapping(reply: _Reply | Exception, expected: type[Exception]) -> None:
    store, wire = _build()
    wire.replies.append(reply)
    with pytest.raises(expected) as caught:
        await store.get("k")
    assert str(caught.value).find("secret-text") == -1
    assert str(caught.value).find("bkt") == -1
    assert caught.value.__cause__ is None


async def test_get_returns_the_body() -> None:
    store, wire = _build()
    wire.replies.append(_Reply(200, b"payload"))
    assert await store.get("k") == b"payload"


async def test_get_tells_a_missing_object_from_a_missing_bucket() -> None:
    store, wire = _build()
    wire.replies.extend([_MISSING, _json({})])
    with pytest.raises(NotFoundError):
        await store.get("k")
    wire.replies.extend([_MISSING, _MISSING])
    with pytest.raises(PortUnavailableError) as caught:
        await store.get("k")
    assert caught.value.reason == "objectstore_bucket_missing"


async def test_head_and_delete_of_missing_things() -> None:
    store, wire = _build()
    wire.replies.extend([_MISSING, _json({})])
    assert await store.head("k") is None
    wire.replies.extend([_MISSING, _json({})])
    await store.delete("k")
    wire.replies.extend([_MISSING, _MISSING])
    with pytest.raises(PortUnavailableError):
        await store.head("k")
    wire.replies.extend([_MISSING, _MISSING])
    with pytest.raises(PortUnavailableError):
        await store.delete("k")


@pytest.mark.parametrize("call", ["put", "put_if_absent"])
async def test_upload_to_a_missing_bucket_is_a_configuration_failure(call: str) -> None:
    store, wire = _build()
    wire.replies.append(_MISSING)
    with pytest.raises(PortUnavailableError) as caught:
        await getattr(store, call)("k", b"x")
    assert caught.value.reason == "objectstore_bucket_missing"


async def test_list_pages_with_prefix_token_and_metadata_in_one_call_per_page() -> None:
    store, wire = _build()
    wire.replies.extend(
        [
            _json(
                {
                    "items": [_object("p/a", metadata={"sha256": "aa"}), _object("p/b")],
                    "nextPageToken": "next-1",
                }
            ),
            _json({"items": [_object("p/c")]}),
        ]
    )
    listed = [i async for i in store.list("p/")]
    assert [(i.name, i.size) for i in listed] == [("p/a", 3), ("p/b", 3), ("p/c", 3)]
    assert dict(listed[0].metadata) == {"sha256": "aa"}
    first, second = wire.sent
    assert first.query["maxResults"] == ["2"]
    assert first.query["prefix"] == ["p/"]
    assert "pageToken" not in first.query
    assert second.query["pageToken"] == ["next-1"]


async def test_listing_a_missing_bucket_is_a_configuration_failure() -> None:
    store, wire = _build()
    wire.replies.append(_MISSING)
    with pytest.raises(PortUnavailableError):
        async for _ in store.list(""):
            pass


def test_local_client_is_anonymous_and_ignores_endpoint_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STORAGE_EMULATOR_HOST", "http://ambient.invalid")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "no-such-file")
    client = gcs.create_gcs_client(load_objectstore_settings({}, env="local"), env="local")
    assert isinstance(client._credentials, AnonymousCredentials)
    assert client._connection.API_BASE_URL == "http://127.0.0.1:29443"


def test_outside_local_credentials_are_required_and_the_service_endpoint_is_fixed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("STORAGE_EMULATOR_HOST", raising=False)
    settings = load_objectstore_settings({}, env="prod")
    with pytest.raises(PortUnavailableError) as caught:
        gcs.create_gcs_client(settings, env="prod")
    assert caught.value.reason == "objectstore_auth_unconfigured"
    monkeypatch.setenv("API_ENDPOINT_OVERRIDE", "http://ambient.invalid")
    client = gcs.create_gcs_client(settings, env="prod", credentials=AnonymousCredentials())
    assert client._connection.API_BASE_URL == "https://storage.googleapis.com"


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
    wire.replies.append(_json(_object("records/x")))
    await BlobQuarantineSink(store).write(_rejected_record(customer_id))
    (sent,) = wire.sent
    assert f'"customer_id": {json.dumps(customer_id.strip())}'.encode() in sent.body


async def test_a_call_leaves_the_event_loop_running() -> None:
    released = threading.Event()
    seen: list[bool] = []

    class _Held(_Wire):
        def send(self, request: Any, *args: Any, **kwargs: Any) -> requests.Response:
            seen.append(released.wait(2))  # only another task on the loop can release it
            return super().send(request, *args, **kwargs)

    wire = _Held()
    wire.replies.append(_json(_object("k")))
    session = requests.Session()
    session.mount("http://", wire)
    settings = load_objectstore_settings({}, env="local")
    client = gcs.create_gcs_client(settings, env="local", http=session)

    async def release() -> None:
        released.set()

    await asyncio.gather(gcs.GcsObjectStore(client, "bkt").put("k", b"x"), release())
    assert seen == [True]
