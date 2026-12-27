"""What the S3 and GCS stores share. A leaf module: it imports neither adapter nor any SDK."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Final

from neurosphere_core.errors import DependencyTransientError, ForbiddenError, InternalError
from neurosphere_core.objectstore.memory import validate_metadata
from neurosphere_core.platform.errors import PortUnavailableError

__all__ = [
    "ATOMIC_UNSUPPORTED",
    "CREATE_ATTEMPTS",
    "bucket_missing",
    "check_metadata",
    "check_name",
    "create_confirmed",
    "forbidden",
    "rejected",
    "transient",
]

ATOMIC_UNSUPPORTED: Final = "objectstore_atomic_create_unsupported"
CREATE_ATTEMPTS: Final = 3
_RETRY_PAUSE_SECONDS: Final = 0.1
_KEY_CHARACTERS: Final = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-.")


def check_name(name: str) -> None:
    if not name:
        raise ValueError("object name must not be empty")


def check_metadata(metadata: Mapping[str, str] | None) -> dict[str, str]:
    """The port's rule, then what an HTTP header would alter or cannot carry.

    Surrounding whitespace is trimmed, not refused: header transport drops it anyway, and the
    quarantine sink writes the unvalidated id of a rejected message, so refusing it would leave
    that message unquarantined and its partition stuck.
    """
    checked = {key: value.strip() for key, value in validate_metadata(metadata).items()}
    for key, value in checked.items():
        if not _KEY_CHARACTERS.issuperset(key):
            raise ValueError("metadata keys may hold only a-z, 0-9, '_', '-' and '.'")
        if not value.isprintable():
            raise ValueError(f"metadata value for {key!r} must be printable")
    return checked


def transient() -> DependencyTransientError:
    return DependencyTransientError("object storage is unavailable", reason="objectstore_transient")


def forbidden() -> ForbiddenError:
    return ForbiddenError("object storage refused the credential or the operation")


def rejected() -> InternalError:
    return InternalError("object storage rejected the request", reason="objectstore_rejected")


def bucket_missing() -> PortUnavailableError:
    """A configuration failure: it must never read as "this object does not exist"."""
    return PortUnavailableError("objectstore_bucket_missing", "the configured bucket is missing")


async def create_confirmed(
    attempt: Callable[[], Awaitable[bool]], exists: Callable[[], Awaitable[bool]]
) -> bool:
    """``put_if_absent`` over a conditional create that reports a refused precondition as False.

    A refusal does not prove the object exists (a concurrent write may still fail; some stores
    refuse a name that is a path prefix of others). Saying False then would tell the archive the
    data is stored when it is not, so False is returned only for an object that can be seen.
    The condition stays on every attempt: there is no check-then-write fallback.

    A write that succeeded but was not acknowledged, and was then retried by the SDK, is refused
    by its own object and so returns False. Callers accept that: the content is stored.
    """
    for number in range(1, CREATE_ATTEMPTS + 1):
        if await attempt():
            return True
        if await exists():
            return False
        if number < CREATE_ATTEMPTS:
            await asyncio.sleep(_RETRY_PAUSE_SECONDS * number)
    raise DependencyTransientError(
        "a conditional create was refused but the object is absent",
        reason="objectstore_create_conflict",
    )
