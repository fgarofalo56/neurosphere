"""Build a store for one purpose. ``credentials`` is where PRP-94 plugs its providers in."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Final, Literal

from neurosphere_adapters_objectstore.probe import probe_atomic_create
from neurosphere_adapters_objectstore.settings import bucket_name, load_objectstore_settings

if TYPE_CHECKING:
    from neurosphere_adapters_objectstore.gcs import GcsObjectStore
    from neurosphere_adapters_objectstore.s3 import S3ObjectStore

__all__ = ["CONDITIONAL_CREATE_PURPOSES", "build_object_store"]

#: The purposes whose callers use ``put_if_absent`` (archive sink, quarantine sink and replay
#: markers). ``replay`` and ``lifecycle_archive`` only read, list and delete, and may hold a
#: credential that cannot write.
CONDITIONAL_CREATE_PURPOSES: Final = frozenset({"archive", "quarantine"})


def _probe_blocking(store: S3ObjectStore | GcsObjectStore) -> None:
    """Run the probe to completion from a synchronous factory, even on a running loop.

    The port factory is synchronous and called while the worker's loop runs. Blocking that loop
    for one start-up round trip is what lets a failure stop the role before it takes work; a
    scheduled task could only report it afterwards. The SDK timeouts bound the wait.
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(lambda: asyncio.run(probe_atomic_create(store))).result()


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
    store: S3ObjectStore | GcsObjectStore
    if backend == "s3":
        from neurosphere_adapters_objectstore import s3

        client = s3.create_s3_client(
            settings,
            env=env,
            credentials=credentials,  # pyright: ignore[reportArgumentType]
        )
        store = s3.S3ObjectStore(client, bucket, owns_client=True)
    else:
        from neurosphere_adapters_objectstore import gcs

        client = gcs.create_gcs_client(
            settings,
            env=env,
            credentials=credentials,  # pyright: ignore[reportArgumentType]
        )
        store = gcs.GcsObjectStore(client, bucket, owns_client=True)
    if purpose in CONDITIONAL_CREATE_PURPOSES:
        try:
            _probe_blocking(store)
        except BaseException:
            client.close()
            raise
    return store
