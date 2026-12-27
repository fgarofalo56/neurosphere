"""The cases the S3 and GCS conformance suites share (PRP-92 item 5).

Each case takes a ``Harness``: one reachable store, the buckets this test created (only those are
removed afterwards) and the clients it opened. The two suite files differ only in their
``Backend``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import socket
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

import pytest
from neurosphere_adapters_objectstore import gcs, s3
from neurosphere_adapters_objectstore.factory import build_object_store
from neurosphere_adapters_objectstore.probe import PROBE_PREFIX
from neurosphere_adapters_objectstore.settings import load_objectstore_settings
from neurosphere_core.errors import NeuroSphereError, NotFoundError
from neurosphere_core.interactions.blob_content import content_blob_name
from neurosphere_core.objectstore import ObjectInfo, ObjectStore

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    # The archive tests' event builder is imported by its repo path, which pyright can resolve.
    sys.path.append(str(_REPO_ROOT))

from neurosphere_workers.archive import BlobArchiveSink  # noqa: E402
from neurosphere_workers.archive.serialize import build_blob, partition_prefix  # noqa: E402
from neurosphere_workers.archive.settings import LOCAL_DEV_PSEUDONYM_KEY  # noqa: E402
from neurosphere_workers.ingestion.models import QuarantineRecord  # noqa: E402
from neurosphere_workers.ingestion.reasons import QuarantineReason  # noqa: E402
from neurosphere_workers.quarantine.blob import (  # noqa: E402
    BlobQuarantineReader,
    BlobQuarantineSink,
    record_blob_name,
)

from services.workers.tests.archive.support import (  # noqa: E402
    T0,
    make_event,
    rich_telemetry,
)


def _load_checks() -> ModuleType:
    name = "conformance_objectstore_checks_portable"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("checks.py"))
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()

#: Hard limit of one case; bucket cleanup runs outside it.
CASE_TIMEOUT_SECONDS = 45
RACE_NAMES = 32
RACE_WRITERS = 8
RACE_CLIENTS = 4


@dataclass(frozen=True)
class Backend:
    kind: Literal["s3", "gcs"]
    port: int
    #: What writes and the factory raise against a bucket that does not exist. SeaweedFS answers a
    #: write with 403, so S3 reports a refusal here; accepted, it still fails loudly.
    missing_bucket_write: tuple[str, str | None]

    def require(self) -> None:
        """Skip without the store, or fail when ``NS_PORTABLE_<BACKEND>_REQUIRED`` is set."""
        try:
            socket.create_connection(("127.0.0.1", self.port), timeout=3).close()
        except OSError:
            message = (
                f"no {self.kind} store at 127.0.0.1:{self.port}; start it with: "
                f"docker compose -f infra/compose/portable/{self.kind}.yml up -d --wait"
            )
            flag = f"NS_PORTABLE_{self.kind.upper()}_REQUIRED"
            if os.environ.get(flag, "0") not in ("", "0", "false"):
                pytest.fail(message, pytrace=False)
            pytest.skip(message)


S3 = Backend("s3", 29000, ("ForbiddenError", None))
GCS = Backend("gcs", 29443, ("PortUnavailableError", "objectstore_bucket_missing"))


@dataclass
class Harness:
    backend: Backend
    buckets: list[str] = field(default_factory=list)
    clients: list[Any] = field(default_factory=list)

    def client(self) -> Any:
        """A new client with the adapter's local rules: dummy keys or anonymous, no profile."""
        settings = load_objectstore_settings({}, env="local")
        create = s3.create_s3_client if self.backend.kind == "s3" else gcs.create_gcs_client
        client = create(settings, env="local")
        self.clients.append(client)
        return client

    def bucket(self) -> str:
        name = f"ns-conf-{uuid.uuid4().hex[:16]}"
        client = self.clients[0] if self.clients else self.client()
        if self.backend.kind == "s3":
            client.create_bucket(Bucket=name)
        else:
            client.create_bucket(name)
        self.buckets.append(name)
        return name

    def store(self, bucket: str, client: Any = None) -> ObjectStore:
        client = client or (self.clients[0] if self.clients else self.client())
        if self.backend.kind == "s3":
            return s3.S3ObjectStore(client, bucket)
        return gcs.GcsObjectStore(client, bucket)

    def fresh(self) -> ObjectStore:
        return self.store(self.bucket())

    def bucket_exists(self, name: str) -> bool:
        client = self.clients[0] if self.clients else self.client()
        if self.backend.kind == "gcs":
            return client.lookup_bucket(name) is not None
        return name in {b["Name"] for b in client.list_buckets()["Buckets"]}

    def _remove(self, name: str) -> None:
        client = self.clients[0]
        if self.backend.kind == "gcs":
            for blob in list(client.list_blobs(name)):
                blob.delete()
            client.bucket(name).delete()
            return
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=name):
            keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            if keys:
                client.delete_objects(Bucket=name, Delete={"Objects": keys, "Quiet": True})
        client.delete_bucket(Bucket=name)

    def close(self) -> None:
        try:
            for name in self.buckets:
                self._remove(name)
        finally:
            for client in self.clients:
                client.close()


@asynccontextmanager
async def open_harness(backend: Backend) -> AsyncIterator[Harness]:
    backend.require()
    harness = Harness(backend)
    try:
        yield harness
    finally:
        await asyncio.to_thread(harness.close)


Case = Callable[[Harness], Awaitable[None]]


# --- atomic create under a race ---------------------------------------------------------------


async def race_first_write_wins(stores: list[ObjectStore]) -> None:
    """``RACE_WRITERS`` writers per name, spread over ``stores``, with different bytes each."""

    async def one(number: int) -> tuple[str, list[bytes], list[bool]]:
        name = f"race/{number:03d}"
        payloads = [f"name-{number}-writer-{w}".encode() for w in range(RACE_WRITERS)]
        results = await asyncio.gather(
            *(stores[w % len(stores)].put_if_absent(name, p) for w, p in enumerate(payloads))
        )
        return name, payloads, results

    # Every write finishes before the first assertion, so a failure leaves nothing running.
    for name, payloads, results in await asyncio.gather(*(one(n) for n in range(RACE_NAMES))):
        assert results.count(True) == 1, f"exactly one writer must create {name}: {results}"
        assert results.count(False) == RACE_WRITERS - 1
        stored = await stores[0].get(name)
        assert stored == payloads[results.index(True)], "stored bytes must be the winner's"


class HeadThenPutStore:
    """Broken twin: ``put_if_absent`` is a ``head`` followed by an unconditional ``put``.

    The barrier holds each writer between the two calls until all have looked, so the lost update
    happens on every run rather than when the timing allows it.
    """

    def __init__(self, inner: ObjectStore, barriers: dict[str, asyncio.Barrier]) -> None:
        self._inner = inner
        self._barriers = barriers

    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        found = await self._inner.head(name)
        await self._barriers.setdefault(name, asyncio.Barrier(RACE_WRITERS)).wait()
        if found is not None:
            return False
        await self._inner.put(name, data, metadata=metadata)
        return True

    async def put(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> None:
        await self._inner.put(name, data, metadata=metadata)

    async def get(self, name: str) -> bytes:
        return await self._inner.get(name)

    async def head(self, name: str) -> ObjectInfo | None:
        return await self._inner.head(name)

    def list(self, prefix: str, *, include_metadata: bool = True) -> AsyncIterator[ObjectInfo]:
        return self._inner.list(prefix, include_metadata=include_metadata)

    async def delete(self, name: str) -> None:
        await self._inner.delete(name)


def _race_stores(harness: Harness) -> list[ObjectStore]:
    bucket = harness.bucket()
    return [harness.store(bucket, harness.client()) for _ in range(RACE_CLIENTS)]


async def case_race_across_clients(harness: Harness) -> None:
    await race_first_write_wins(_race_stores(harness))


async def case_broken_twin_fails_shared_check(harness: Harness) -> None:
    barriers: dict[str, asyncio.Barrier] = {}
    store = HeadThenPutStore(harness.fresh(), barriers)
    with pytest.raises(AssertionError, match="exactly one writer"):
        await checks.check_first_write_wins_under_concurrency(lambda: store)


async def case_broken_twin_fails_race(harness: Harness) -> None:
    barriers: dict[str, asyncio.Barrier] = {}
    twins: list[ObjectStore] = [HeadThenPutStore(s, barriers) for s in _race_stores(harness)]
    with pytest.raises(AssertionError, match="exactly one writer"):
        await race_first_write_wins(twins)


# --- the archive and quarantine sinks ---------------------------------------------------------


async def _everything(store: ObjectStore) -> dict[str, tuple[bytes, dict[str, str]]]:
    return {
        info.name: (await store.get(info.name), dict(info.metadata))
        async for info in store.list("")
    }


async def case_archive_sink_round_trip(harness: Harness) -> None:
    store = harness.fresh()
    event = await make_event(rich_telemetry(), "evt-conformance-1", T0)
    expected = build_blob(event, LOCAL_DEV_PSEUDONYM_KEY.get_secret_value().encode())
    sink = BlobArchiveSink(store, cloud="commercial", pseudonym_key=LOCAL_DEV_PSEUDONYM_KEY)

    await sink.write(event)
    first = await _everything(store)
    assert first == {expected.name: (expected.data, {"sha256": expected.sha256})}
    await sink.write(event)
    assert await _everything(store) == first

    # An identical rewrite would look the same, so mark the stored object and write once more.
    await store.put(expected.name, b"already-there", metadata={"sha256": expected.sha256})
    await sink.write(event)
    assert await store.get(expected.name) == b"already-there"

    customer, domain = event.message.customer_id, "dom-a"
    manifest = await sink.build_manifest(customer, domain, T0.date())
    assert [(e.doc_id, e.sha256) for e in manifest.entries] == [(event.doc_id, expected.sha256)]
    assert expected.name.startswith(partition_prefix(customer, domain, T0.date()))


def _record(doc_id: str, reason: QuarantineReason, customer_id: str) -> QuarantineRecord:
    return QuarantineRecord(
        doc_id=doc_id,
        reason=reason,
        attempts=1,
        partition_id="0",
        offset="1",
        sequence_number=1,
        enqueued_time=T0,
        quarantined_at=T0,
        customer_id=customer_id,
        payload_sha256="0" * 64,
        payload_bytes=2,
    )


async def case_quarantine_sink_round_trip(harness: Harness) -> None:
    store = harness.fresh()
    sink, reader = BlobQuarantineSink(store), BlobQuarantineReader(store)
    wire = _record("doc-wire", QuarantineReason.INVALID_WIRE, "cust-a")
    schema = _record("doc-schema", QuarantineReason.INVALID_SCHEMA, "cust-b")
    # Reviewed regression: the id of a rejected message is unvalidated; refusing its spaces left
    # the message unquarantined and the partition stuck.
    spaced = _record("doc-spaced", QuarantineReason.INVALID_SCHEMA, "  cust-spaced  ")
    for record in (wire, schema, spaced):
        await sink.write(record)
    await sink.write(_record("doc-wire", QuarantineReason.CLOUD_MISMATCH, "cust-z"))

    assert await reader.list_doc_ids() == ["doc-schema", "doc-spaced", "doc-wire"]
    by_reason = await reader.list_doc_ids(reason=QuarantineReason.INVALID_SCHEMA)
    assert by_reason == ["doc-schema", "doc-spaced"]
    assert await reader.list_doc_ids(customer_id="cust-a") == ["doc-wire"]
    assert await reader.list_doc_ids(customer_id="cust-spaced") == ["doc-spaced"]
    assert await reader.list_doc_ids(customer_id="cust-z") == []
    stored = await store.head(record_blob_name("doc-spaced"))
    assert stored is not None
    assert stored.metadata["customer_id"] == "cust-spaced"
    for record in (wire, schema, spaced):
        assert await reader.get(record.doc_id) == record
    assert await reader.get("doc-absent") is None

    assert await reader.is_replayed("doc-wire") is False
    first = await reader.mark_replayed("doc-wire", at=T0)
    second = await reader.mark_replayed("doc-wire", at=T0)
    assert (first, second) == (True, False)
    assert await reader.is_replayed("doc-wire") is True
    assert await reader.is_replayed("doc-schema") is False


# --- interaction content, at the port ---------------------------------------------------------

_DOMAIN = "commercial:acme:hr:domain:finance/payroll"


def _content_name(domain: str, customer: str = "cust-a") -> str:
    return content_blob_name(customer, domain, T0, str(uuid.uuid4()))


async def case_interaction_content_port_semantics(harness: Harness) -> None:
    """What ``EncryptedInteractionStore`` needs from its content backend: create-only, read,
    then a blob delete that is idempotent and never silently fails, before the index delete.

    ``BlobInteractionContent`` takes an Azure container, so it is not run here.
    """
    store = harness.fresh()
    name, other = _content_name(_DOMAIN), _content_name(_DOMAIN, "cust-b")
    envelope = b"NSEV" + bytes(range(256))
    first = await store.put_if_absent(name, envelope)
    second = await store.put_if_absent(name, b"replacement")
    assert (first, second) == (True, False)
    await store.put(other, b"neighbour")
    assert await store.get(name) == envelope
    prefix = name.split("/", 1)[0] + "/"
    assert [i.name async for i in store.list(prefix)] == [name]

    # A delete that cannot happen must raise, or the caller would go on to drop the index entry.
    with pytest.raises(NeuroSphereError) as caught:
        await harness.store(f"ns-conf-absent-{uuid.uuid4().hex[:12]}").delete(name)
    assert getattr(caught.value, "reason", None) == "objectstore_bucket_missing"
    assert await _delete_then_read(store, name) == "gone"
    assert await _delete_then_read(store, name) == "gone"  # a rerun of a partial purge
    assert await store.get(other) == b"neighbour"


async def _delete_then_read(store: ObjectStore, name: str) -> str:
    await store.delete(name)
    if await store.head(name) is not None or [i async for i in store.list(name)]:
        return "still listed"
    try:
        await store.get(name)
    except NotFoundError:
        return "gone"
    return "still readable"


async def case_long_interaction_names(harness: Harness) -> None:
    """The widest customer and domain ids, with the domain's ``/`` percent-encoded in the name.

    Both real stores cap a key at 1,024 bytes, so this stays under it.
    """
    store = harness.fresh()
    domain = ("commercial:acme:hr:domain:" + "finance/" * 70)[:512]
    name = _content_name(domain, "c" * 128)
    assert 800 < len(name) <= 1024
    created = await store.put_if_absent(name, b"x")
    assert created is True
    assert await store.get(name) == b"x"
    assert [i.name async for i in store.list("c" * 128 + "/")] == [name]
    assert await _delete_then_read(store, name) == "gone"


# --- large objects and the factory ------------------------------------------------------------


async def case_large_object(harness: Harness) -> None:
    """9 MiB: over the 5 MiB criterion and over the size at which GCS switches to resumable."""
    store = harness.fresh()
    data = os.urandom(9 * 1024 * 1024)
    first = await store.put_if_absent("large/object", data, metadata={"sha256": "ab12"})
    second = await store.put_if_absent("large/object", data[::-1])
    assert (first, second) == (True, False)
    assert await store.get("large/object") == data, "large object changed in the store"
    info = await store.head("large/object")
    assert info is not None
    assert (info.size, dict(info.metadata)) == (len(data), {"sha256": "ab12"})


async def case_factory_probes_and_leaves_nothing(harness: Harness) -> None:
    bucket = harness.bucket()
    built = build_object_store(
        harness.backend.kind, "archive", environ={"NS_ARCHIVE_CONTAINER": bucket}, env="local"
    )
    try:
        assert [i.name async for i in built.list(PROBE_PREFIX)] == []
        assert [i.name async for i in built.list("")] == []
        created = await built.put_if_absent("k", b"v")
        assert created is True
        assert await harness.store(bucket).get("k") == b"v"
    finally:
        await built.close()


async def case_factory_missing_bucket_fails_at_startup(harness: Harness) -> None:
    harness.client()
    absent = f"ns-conf-absent-{uuid.uuid4().hex[:12]}"
    with pytest.raises(NeuroSphereError) as caught:
        build_object_store(
            harness.backend.kind, "archive", environ={"NS_ARCHIVE_CONTAINER": absent}, env="local"
        )
    error = caught.value
    kind, reason = harness.backend.missing_bucket_write
    assert type(error).__name__ == kind
    if reason is not None:
        assert error.reason == reason
    assert harness.bucket_exists(absent) is False


def _shared(name: str) -> Case:
    async def case(harness: Harness) -> None:
        await checks.CHECKS[name](harness.fresh)

    return case


CASES: dict[str, Case] = {
    **{f"check_{name}": _shared(name) for name in sorted(checks.CHECKS)},
    "race_across_clients": case_race_across_clients,
    "broken_twin_fails_shared_check": case_broken_twin_fails_shared_check,
    "broken_twin_fails_race": case_broken_twin_fails_race,
    "archive_sink_round_trip": case_archive_sink_round_trip,
    "quarantine_sink_round_trip": case_quarantine_sink_round_trip,
    "interaction_content_port_semantics": case_interaction_content_port_semantics,
    "long_interaction_names": case_long_interaction_names,
    "large_object": case_large_object,
    "factory_probes_and_leaves_nothing": case_factory_probes_and_leaves_nothing,
    "factory_missing_bucket_fails_at_startup": case_factory_missing_bucket_fails_at_startup,
}


async def run_case(backend: Backend, name: str) -> None:
    async with open_harness(backend) as harness, asyncio.timeout(CASE_TIMEOUT_SECONDS):
        await CASES[name](harness)
