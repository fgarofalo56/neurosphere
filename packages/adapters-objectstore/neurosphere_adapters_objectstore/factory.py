"""Build a store for one purpose. ``credentials`` come from the
target's ``OBJECT_STORE_AUTH`` hook (``neurosphere_core.platform.auth_hooks``)."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Mapping
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any, Final, Literal

from neurosphere_adapters_objectstore.common import transient
from neurosphere_adapters_objectstore.probe import probe_atomic_create
from neurosphere_adapters_objectstore.settings import (
    ObjectStoreSettings,
    bucket_name,
    load_objectstore_settings,
)

if TYPE_CHECKING:
    from neurosphere_adapters_objectstore.gcs import GcsObjectStore
    from neurosphere_adapters_objectstore.s3 import S3ObjectStore

__all__ = ["CONDITIONAL_CREATE_PURPOSES", "build_object_store"]

#: The purposes whose callers use ``put_if_absent`` (archive sink, quarantine sink and replay
#: markers). ``replay`` and ``lifecycle_archive`` only read, list and delete, and may hold a
#: credential that cannot write.
CONDITIONAL_CREATE_PURPOSES: Final = frozenset({"archive", "quarantine"})


#: The probe blocks the event loop that every role and ``/healthz`` share, so it is bounded as a
#: whole, and each request more tightly still with no SDK retry. A slow store is retried later.
PROBE_DEADLINE_SECONDS: Final = 4.0
PROBE_CONNECT_TIMEOUT_SECONDS: Final = 2.0
PROBE_READ_TIMEOUT_SECONDS: Final = 3.0


def _probe_blocking(store: S3ObjectStore | GcsObjectStore) -> None:
    """Run the probe to completion from a synchronous factory, even on a running loop.

    Blocking that loop is what lets a failure stop the role before it takes work; a scheduled task
    could only report it afterwards. The thread is a daemon and is abandoned at the deadline:
    socket timeouts alone do not bound name lookups or a reply that trickles in.
    """
    done: Future[None] = Future()

    def run() -> None:
        try:
            asyncio.run(probe_atomic_create(store))
        except BaseException as exc:  # handed to the caller below
            done.set_exception(exc)
        else:
            done.set_result(None)

    thread = threading.Thread(target=run, name="objectstore-probe", daemon=True)
    thread.start()
    thread.join(PROBE_DEADLINE_SECONDS)
    if not done.done():
        raise transient()
    done.result()


def _open(
    backend: Literal["s3", "gcs"],
    bucket: str,
    settings: ObjectStoreSettings,
    env: str,
    credentials: object | None,
    *,
    probing: bool,
) -> tuple[Any, S3ObjectStore | GcsObjectStore]:
    """A client and the store over it; ``probing`` selects the short-lived probe's limits."""
    if backend == "s3":
        from neurosphere_adapters_objectstore import s3

        limits: dict[str, Any] = {}
        if probing:
            limits = {
                "connect_timeout": PROBE_CONNECT_TIMEOUT_SECONDS,
                "read_timeout": PROBE_READ_TIMEOUT_SECONDS,
                "attempts": 1,
            }
        client = s3.create_s3_client(
            settings,
            env=env,
            credentials=credentials,  # pyright: ignore[reportArgumentType]
            **limits,
        )
        return client, s3.S3ObjectStore(client, bucket, owns_client=True, offload=not probing)

    from neurosphere_adapters_objectstore import gcs

    client = gcs.create_gcs_client(
        settings,
        env=env,
        credentials=credentials,  # pyright: ignore[reportArgumentType]
    )
    timeout = (PROBE_CONNECT_TIMEOUT_SECONDS, PROBE_READ_TIMEOUT_SECONDS)
    return client, gcs.GcsObjectStore(
        client,
        bucket,
        owns_client=True,
        timeout=timeout if probing else gcs.TIMEOUT,
        retries=not probing,
        offload=not probing,
    )


def build_object_store(
    backend: Literal["s3", "gcs"],
    purpose: str,
    *,
    environ: Mapping[str, str],
    env: str,
    credentials: object | None = None,
) -> S3ObjectStore | GcsObjectStore:
    """The store for ``purpose``, probed when its callers rely on conditional create.

    ``credentials`` is a ``botocore`` ``Credentials`` for S3 and a ``google.auth`` one for GCS.
    """
    bucket = bucket_name(environ, purpose)
    settings = load_objectstore_settings(environ, env=env)
    client, store = _open(backend, bucket, settings, env, credentials, probing=False)
    if purpose in CONDITIONAL_CREATE_PURPOSES:
        try:
            probe_client, probe_store = _open(
                backend, bucket, settings, env, credentials, probing=True
            )
            try:
                _probe_blocking(probe_store)
            finally:
                probe_client.close()
        except BaseException:
            client.close()
            raise
    return store
