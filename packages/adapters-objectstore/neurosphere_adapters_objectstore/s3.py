"""``S3ObjectStore``: the ``ObjectStore`` port over boto3 (Amazon S3 and compatible stores).

boto3 is synchronous: every call runs through ``asyncio.to_thread`` behind a bounded semaphore.
Failures become taxonomy errors raised ``from None``, because SDK text names the endpoint and
bucket.
"""

from __future__ import annotations

import asyncio
import os
from collections import deque
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import suppress
from types import MappingProxyType
from typing import Any, Final

from boto3.session import Session as Boto3Session
from botocore import exceptions as boto_errors
from botocore.config import Config
from botocore.credentials import Credentials
from botocore.parsers import ResponseParserError
from botocore.session import Session as BotocoreSession
from neurosphere_core.errors import NeuroSphereError, NotFoundError, PayloadTooLargeError
from neurosphere_core.objectstore.ports import ObjectInfo
from neurosphere_core.platform.errors import PortUnavailableError
from urllib3.exceptions import HTTPError as Urllib3Error

from neurosphere_adapters_objectstore.common import (
    ATOMIC_UNSUPPORTED,
    bucket_missing,
    check_metadata,
    check_name,
    create_confirmed,
    forbidden,
    rejected,
    transient,
)
from neurosphere_adapters_objectstore.settings import ObjectStoreSettings

__all__ = ["S3ObjectStore", "create_s3_client"]

CONCURRENCY: Final = 16
CONNECT_TIMEOUT_SECONDS: Final = 5
#: Losers of a contended conditional create were measured waiting up to 6 s.
READ_TIMEOUT_SECONDS: Final = 60
_DUMMY: Final = "local"
_THROTTLED: Final = frozenset(
    {"SlowDown", "RequestTimeout", "Throttling", "ThrottlingException", "OperationAborted"}
)
_DENIED: Final = frozenset(
    {"AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch", "ExpiredToken"}
)


class _FixedCredentials:
    """A credential chain holding only the injected credentials."""

    def __init__(self, credentials: Credentials) -> None:
        self._credentials = credentials

    def load_credentials(self) -> Credentials:
        return self._credentials


def create_s3_client(
    settings: ObjectStoreSettings,
    *,
    env: str,
    credentials: Credentials | None = None,
    pool: int = CONCURRENCY,
    connect_timeout: float = CONNECT_TIMEOUT_SECONDS,
    read_timeout: float = READ_TIMEOUT_SECONDS,
    attempts: int = 3,
) -> Any:
    """A client that takes nothing from AWS config files, profiles or instance metadata.

    ``NS_ENV=local`` always signs with dummy keys. Elsewhere ``credentials`` are required.
    """
    local = env == "local"
    if not local and credentials is None:
        raise PortUnavailableError(
            "objectstore_auth_unconfigured",
            "no object storage credential provider is configured for this environment",
        )
    botocore_session = BotocoreSession(
        session_vars={
            "profile": (None, None, None, None),
            "config_file": (None, None, os.devnull, None),
            "credentials_file": (None, None, os.devnull, None),
        }
    )
    keys: dict[str, str] = {}
    if local:
        keys = {"aws_access_key_id": _DUMMY, "aws_secret_access_key": _DUMMY}
    elif credentials is not None:
        botocore_session.register_component("credential_provider", _FixedCredentials(credentials))
    config = Config(
        connect_timeout=connect_timeout,
        read_timeout=read_timeout,
        retries={"mode": "standard", "total_max_attempts": attempts},
        max_pool_connections=pool,
        s3={"addressing_style": "path" if settings.s3_force_path_style else "auto"},
        # Only NS_OBJECTSTORE_S3_ENDPOINT_URL may redirect, never AWS_ENDPOINT_URL_S3.
        ignore_configured_endpoint_urls=True,
    )
    session = Boto3Session(botocore_session=botocore_session)
    return session.client(
        "s3",
        region_name=settings.s3_region,
        endpoint_url=settings.s3_endpoint_url,
        config=config,
        **keys,  # pyright: ignore[reportArgumentType]
    )


def _status_and_code(exc: boto_errors.ClientError) -> tuple[int, str]:
    response: Mapping[str, Any] = exc.response
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    return int(status), str(response.get("Error", {}).get("Code", ""))


def _translate(exc: Exception) -> NeuroSphereError | None:
    if isinstance(exc, boto_errors.ClientError):
        status, code = _status_and_code(exc)
        if code == "NoSuchBucket":
            return bucket_missing()
        if status == 404 or code == "NoSuchKey":
            return NotFoundError("object not found")
        if status in {401, 403} or code in _DENIED:
            return forbidden()
        if status == 429 or status >= 500 or code in _THROTTLED or status == 409:
            return transient()
        if status == 413 or code == "EntityTooLarge":
            return PayloadTooLargeError("the object is too large for the store")
        return rejected()
    if isinstance(exc, boto_errors.NoCredentialsError | boto_errors.PartialCredentialsError):
        return forbidden()
    if isinstance(
        exc,
        boto_errors.ConnectionError
        | boto_errors.HTTPClientError
        | boto_errors.ResponseStreamingError
        | boto_errors.FlexibleChecksumError
        | boto_errors.IncompleteReadError
        | ResponseParserError
        | Urllib3Error
        | OSError
        | TimeoutError,
    ):
        return transient()
    if isinstance(exc, boto_errors.BotoCoreError):
        return rejected()
    return None


class S3ObjectStore:
    """``ObjectStore`` over one bucket. ``client`` is a boto3 S3 client.

    ``offload=False`` runs SDK calls on the calling thread, for the startup probe only: it has a
    thread of its own that can be abandoned, which an executor thread cannot.
    """

    def __init__(
        self,
        client: Any,
        bucket: str,
        *,
        concurrency: int = CONCURRENCY,
        page_size: int = 1000,
        owns_client: bool = False,
        offload: bool = True,
    ) -> None:
        self._client = client
        self._bucket = bucket
        self._window = concurrency
        self._slots = asyncio.Semaphore(concurrency)
        self._page_size = page_size
        self._owns_client = owns_client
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

    def _put_arguments(self, name: str, data: bytes, meta: dict[str, str]) -> dict[str, Any]:
        return {"Bucket": self._bucket, "Key": name, "Body": data, "Metadata": meta}

    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        check_name(name)
        arguments = self._put_arguments(name, data, check_metadata(metadata))

        def create() -> bool:
            try:
                self._client.put_object(IfNoneMatch="*", **arguments)
            except boto_errors.ClientError as exc:
                status, code = _status_and_code(exc)
                if status in {409, 412}:
                    return False
                if status == 501 or code == "NotImplemented":
                    raise PortUnavailableError(
                        ATOMIC_UNSUPPORTED, "the store does not support conditional create"
                    ) from None
                raise
            return True

        async def exists() -> bool:
            return await self.head(name) is not None

        return await create_confirmed(lambda: self._call(create), exists)

    async def put(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> None:
        check_name(name)
        arguments = self._put_arguments(name, data, check_metadata(metadata))
        await self._call(lambda: self._client.put_object(**arguments))

    async def get(self, name: str) -> bytes:
        check_name(name)

        def read() -> bytes:
            response = self._client.get_object(Bucket=self._bucket, Key=name)
            with response["Body"] as body:
                return bytes(body.read())

        return await self._call(read)

    async def head(self, name: str) -> ObjectInfo | None:
        """Telling a missing object from a missing bucket needs list permission on the bucket."""
        check_name(name)
        try:
            found = await self._call(
                lambda: self._client.head_object(Bucket=self._bucket, Key=name)
            )
        except NotFoundError:
            # A HEAD reply has no body, so a missing bucket looks the same. A listing does not.
            await self._call(
                lambda: self._client.list_objects_v2(Bucket=self._bucket, Prefix=name, MaxKeys=1)
            )
            return None
        return ObjectInfo(
            name=name,
            size=int(found.get("ContentLength", 0)),
            metadata=MappingProxyType(dict(found.get("Metadata", {}))),
        )

    async def delete(self, name: str) -> None:
        check_name(name)
        # A missing bucket is not a NotFoundError, so it is still raised.
        with suppress(NotFoundError):
            await self._call(lambda: self._client.delete_object(Bucket=self._bucket, Key=name))

    async def _pages(self, prefix: str) -> AsyncIterator[list[dict[str, Any]]]:
        arguments: dict[str, Any] = {
            "Bucket": self._bucket,
            "Prefix": prefix,
            "MaxKeys": self._page_size,
        }
        while True:
            page = await self._call(lambda: self._client.list_objects_v2(**arguments))
            yield list(page.get("Contents", []))
            if not page.get("IsTruncated"):
                return
            arguments["ContinuationToken"] = page["NextContinuationToken"]

    async def list(
        self, prefix: str, *, include_metadata: bool = True
    ) -> AsyncIterator[ObjectInfo]:
        async for page in self._pages(prefix):
            if include_metadata:
                async for info in self._with_metadata([str(item["Key"]) for item in page]):
                    yield info
                continue
            for item in page:
                yield ObjectInfo(name=str(item["Key"]), size=int(item.get("Size", 0)))

    async def _with_metadata(self, names: list[str]) -> AsyncIterator[ObjectInfo]:
        """One HEAD per name, at most ``concurrency`` in flight, yielded in listing order."""
        pending: deque[asyncio.Task[ObjectInfo | None]] = deque()
        remaining = deque(names)
        try:
            while remaining or pending:
                while remaining and len(pending) < self._window:
                    pending.append(asyncio.create_task(self.head(remaining.popleft())))
                info = await pending.popleft()
                if info is not None:  # deleted since the listing
                    yield info
        finally:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
