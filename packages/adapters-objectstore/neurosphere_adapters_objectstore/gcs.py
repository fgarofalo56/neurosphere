"""``GcsObjectStore``: the ``ObjectStore`` port over google-cloud-storage.

The library is synchronous: every call runs through ``asyncio.to_thread`` behind a bounded
semaphore. Failures become taxonomy errors raised ``from None``, because library text names the
endpoint and bucket.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from types import MappingProxyType
from typing import Any, Final

import requests
from google.api_core import exceptions as api_errors
from google.auth import exceptions as auth_errors
from google.auth.credentials import AnonymousCredentials, Credentials
from google.cloud import storage
from google.cloud.storage import exceptions as storage_errors
from google.cloud.storage.retry import DEFAULT_RETRY
from neurosphere_core.errors import NeuroSphereError, NotFoundError, PayloadTooLargeError
from neurosphere_core.objectstore.ports import ObjectInfo
from neurosphere_core.platform.errors import PortUnavailableError

from neurosphere_adapters_objectstore.common import (
    bucket_missing,
    check_metadata,
    check_name,
    create_confirmed,
    forbidden,
    rejected,
    transient,
)
from neurosphere_adapters_objectstore.settings import ObjectStoreSettings

__all__ = ["GcsObjectStore", "create_gcs_client"]

#: The library's HTTP connection pool holds 10.
CONCURRENCY: Final = 10
#: (connect, read) for each request.
TIMEOUT: Final = (5, 60)
#: The library's default keeps retrying for 120 s.
_RETRY: Final = DEFAULT_RETRY.with_timeout(30.0)
_SERVICE: Final = "https://storage.googleapis.com"


def create_gcs_client(
    settings: ObjectStoreSettings,
    *,
    env: str,
    credentials: Credentials | None = None,
    http: requests.Session | None = None,
) -> Any:
    """``NS_ENV=local`` is always anonymous. Elsewhere ``credentials`` are required.

    Credentials and endpoint are always passed, so application default credentials and endpoint
    environment variables are never consulted.
    """
    local = env == "local"
    if local:
        credentials = AnonymousCredentials()
    if credentials is None:
        raise PortUnavailableError(
            "objectstore_auth_unconfigured",
            "no object storage credential provider is configured for this environment",
        )
    client: Any = storage.Client(
        project=settings.gcs_project,
        credentials=credentials,
        client_options={"api_endpoint": settings.gcs_api_endpoint if local else _SERVICE},
        _http=http,
    )
    # Otherwise the library starts a background buckets.get for every bucket it sees: a
    # call that needs a permission this store does not and that no failure here reports.
    client._bucket_metadata_cache = None
    return client


def _translate(exc: Exception) -> NeuroSphereError | None:
    if isinstance(exc, api_errors.GoogleAPICallError):
        status = int(exc.code or 0)
        if status == 404:
            return NotFoundError("object not found")
        if status in {401, 403}:
            return forbidden()
        if status in {408, 409, 429} or status >= 500:
            return transient()
        if status == 413:
            return PayloadTooLargeError("the object is too large for the store")
        return rejected()
    if isinstance(exc, auth_errors.GoogleAuthError):
        temporary = isinstance(exc, auth_errors.TransportError) or bool(
            getattr(exc, "retryable", False)
        )
        return transient() if temporary else forbidden()
    if isinstance(
        exc,
        api_errors.RetryError
        | storage_errors.DataCorruption
        | storage_errors.InvalidResponse
        | requests.RequestException
        | OSError
        | TimeoutError,
    ):
        return transient()
    return None


def _info(name: str, blob: Any, *, include_metadata: bool) -> ObjectInfo:
    metadata: dict[str, str] = dict(blob.metadata or {}) if include_metadata else {}
    return ObjectInfo(name=name, size=int(blob.size or 0), metadata=MappingProxyType(metadata))


class GcsObjectStore:
    """``ObjectStore`` over one bucket. ``client`` is a ``google.cloud.storage.Client``.

    The startup probe passes a short ``timeout``, ``retries=False`` and ``offload=False``: it has
    a thread of its own that can be abandoned, which an executor thread cannot.
    """

    def __init__(
        self,
        client: Any,
        bucket: str,
        *,
        concurrency: int = CONCURRENCY,
        page_size: int = 1000,
        owns_client: bool = False,
        timeout: tuple[float, float] = TIMEOUT,
        retries: bool = True,
        offload: bool = True,
    ) -> None:
        self._client = client
        self._bucket_name = bucket
        self._bucket = client.bucket(bucket)
        self._slots = asyncio.Semaphore(concurrency)
        self._page_size = page_size
        self._owns_client = owns_client
        self._timeout = timeout
        self._retry = _RETRY if retries else None
        self._offload = offload

    async def close(self) -> None:
        if self._owns_client:
            await asyncio.to_thread(self._client.close)

    async def _call[T](self, call: Callable[[], T]) -> T:
        async with self._slots:
            try:
                return await asyncio.to_thread(call) if self._offload else call()
            except Exception as exc:
                mapped = _translate(exc)
                if mapped is None:
                    raise
                raise mapped from None

    async def _require_bucket(self) -> None:
        """A 404 for an object also covers a missing bucket; a listing tells them apart."""

        def probe() -> None:
            found = self._client.list_blobs(
                self._bucket_name, max_results=1, timeout=self._timeout, retry=self._retry
            )
            list(found)

        try:
            await self._call(probe)
        except NotFoundError:
            raise bucket_missing() from None

    def _upload(
        self, name: str, data: bytes, meta: dict[str, str], *, generation: int | None
    ) -> None:
        blob = self._bucket.blob(name)
        blob.metadata = meta or None
        blob.upload_from_string(
            data,
            content_type="application/octet-stream",
            if_generation_match=generation,
            timeout=self._timeout,
            retry=self._retry,
        )

    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        check_name(name)
        meta = check_metadata(metadata)

        def create() -> bool:
            try:
                self._upload(name, data, meta, generation=0)
            except (api_errors.PreconditionFailed, api_errors.Conflict):
                return False
            return True

        async def attempt() -> bool:
            try:
                return await self._call(create)
            except NotFoundError:  # an upload can only miss its bucket
                raise bucket_missing() from None

        async def exists() -> bool:
            return await self.head(name) is not None

        return await create_confirmed(attempt, exists)

    async def put(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> None:
        check_name(name)
        meta = check_metadata(metadata)
        try:
            await self._call(lambda: self._upload(name, data, meta, generation=None))
        except NotFoundError:
            raise bucket_missing() from None

    async def get(self, name: str) -> bytes:
        check_name(name)

        def read() -> bytes:
            blob = self._bucket.blob(name)
            return bytes(blob.download_as_bytes(timeout=self._timeout, retry=self._retry))

        try:
            return await self._call(read)
        except NotFoundError:
            await self._require_bucket()
            raise

    async def head(self, name: str) -> ObjectInfo | None:
        """Telling a missing object from a missing bucket needs list permission on the bucket."""
        check_name(name)
        blob = await self._call(
            lambda: self._bucket.get_blob(name, timeout=self._timeout, retry=self._retry)
        )
        if blob is None:
            await self._require_bucket()
            return None
        return _info(name, blob, include_metadata=True)

    async def delete(self, name: str) -> None:
        check_name(name)
        try:
            await self._call(
                lambda: self._bucket.blob(name).delete(timeout=self._timeout, retry=self._retry)
            )
        except NotFoundError:
            await self._require_bucket()

    async def list(
        self, prefix: str, *, include_metadata: bool = True
    ) -> AsyncIterator[ObjectInfo]:
        def start() -> Any:
            found = self._client.list_blobs(
                self._bucket_name,
                prefix=prefix,
                page_size=self._page_size,
                timeout=self._timeout,
                retry=self._retry,
            )
            return found.pages

        def next_page() -> list[Any] | None:
            page = next(pages, None)
            return None if page is None else list(page)

        try:
            pages = await self._call(start)
            while (blobs := await self._call(next_page)) is not None:
                for blob in blobs:
                    yield _info(str(blob.name), blob, include_metadata=include_metadata)
        except NotFoundError:  # a listing can only miss its bucket
            raise bucket_missing() from None
