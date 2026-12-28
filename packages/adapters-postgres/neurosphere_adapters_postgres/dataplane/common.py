"""What the data-plane stores share: paging, document cleanup and per-store failure reasons."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any, Final

from neurosphere_core.errors import DependencyTransientError, ForbiddenError, InternalError

from neurosphere_adapters_postgres.collection import (
    ETAG_FIELD,
    Document,
    Partition,
    PgCollection,
    PgQuery,
    Scalar,
)

__all__ = ["PAGE_SIZE", "body_of", "pages", "store_errors"]

PAGE_SIZE: Final = 1_000


def body_of(document: Document) -> dict[str, Any]:
    """The stored document without its concurrency token."""
    return {key: value for key, value in document.items() if key != ETAG_FIELD}


async def pages(
    rows: PgCollection,
    partition: Partition,
    *,
    eq: tuple[tuple[str, Scalar], ...] = (),
    any_of: tuple[tuple[str, tuple[str | int | bool, ...]], ...] = (),
    compare: tuple[Any, ...] = (),
) -> AsyncIterator[Document]:
    """Every matching document of one partition, by ``id``, one bounded page at a time."""
    after: str | None = None
    while True:
        query = PgQuery(
            limit=PAGE_SIZE, eq=eq, any_of=any_of, compare=compare, order="id", after=after
        )
        found = await rows.query(partition, query)
        for document in found:
            yield document
        if len(found) < PAGE_SIZE:
            return
        after = str(found[-1]["id"])


@contextmanager
def store_errors(reason: str, message: str) -> Iterator[None]:
    """A database failure as this store's own reason code, as its Cosmos twin reports it.

    Conflicts, missing documents and invalid input pass through unchanged.
    """
    try:
        yield
    except (DependencyTransientError, ForbiddenError, InternalError) as exc:
        raise DependencyTransientError(message, reason=reason) from exc
