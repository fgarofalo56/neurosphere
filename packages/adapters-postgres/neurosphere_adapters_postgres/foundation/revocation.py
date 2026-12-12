"""Principal revocation on PostgreSQL: the ``revocations`` table, one document per principal.

Same contract and reason codes as the Cosmos store. Absent (never revoked, or retention over) is
the only ``None``. EVERY other failure, including a refused login or a missing privilege, is
``dependency_transient`` with ``revocation_store_unavailable``: an outage is never "not revoked".
A document that does not validate is ``revocation_entry_invalid``.

Retention is the row's ``expires_at``, set by the database clock on every write. A blocking
(``until_lifted``) entry is written without one, which also clears the expiry of the entry it
replaces, so a block can never lapse; lifting it starts retention again.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from neurosphere_core.auth.revocation.model import (
    DEFAULT_REVOCATION_RETENTION_SECONDS,
    RevocationEntry,
    lifted_entry,
    merge_entries,
    revocation_document_id,
)
from neurosphere_core.auth.revocation.store import no_active_block
from neurosphere_core.errors import DependencyTransientError, StaleVersionError
from pydantic import ValidationError

from neurosphere_adapters_postgres.collection import ETAG_FIELD, PgCollection

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["MAX_PUT_ATTEMPTS", "REVOCATION_CONTAINER", "PostgresRevocationStore"]

# The Cosmos module defines the same values. Importing it here would load the Azure SDK, so a test
# pins the equality instead.
REVOCATION_CONTAINER: Final = "revocations"
REVOCATION_DOC_TYPE: Final = "revocation"
MAX_PUT_ATTEMPTS: Final = 3
_STORAGE_FIELDS: Final = frozenset({"id", "doc_type"})


def _unavailable() -> DependencyTransientError:
    return DependencyTransientError(
        "revocation store unavailable", reason="revocation_store_unavailable"
    )


def _contended() -> DependencyTransientError:
    return DependencyTransientError(
        "revocation store write contended", reason="revocation_store_conflict"
    )


def _invalid(detail: str) -> DependencyTransientError:
    return DependencyTransientError(
        detail, reason="revocation_entry_invalid", upstream_invalid=True
    )


def _body(entry: RevocationEntry) -> dict[str, Any]:
    body: dict[str, Any] = {
        **entry.model_dump(mode="json", exclude_none=True),
        "id": revocation_document_id(entry.principal_id),
        "doc_type": REVOCATION_DOC_TYPE,
    }
    if body.get("mode") == "issued_before":
        del body["mode"]  # the default mode is not stored: same document shape as Cosmos
    return body


class PostgresRevocationStore:
    """``RevocationStore`` with bounded optimistic writes (``MAX_PUT_ATTEMPTS`` in total)."""

    def __init__(
        self, db: PgDatabase, *, retention_seconds: int = DEFAULT_REVOCATION_RETENTION_SECONDS
    ) -> None:
        if retention_seconds < 1:
            raise ValueError("retention_seconds must be at least 1")
        self._rows = PgCollection(db, REVOCATION_CONTAINER)
        self._retention = retention_seconds

    async def _read(self, principal_id: str) -> tuple[RevocationEntry, str] | None:
        document_id = revocation_document_id(principal_id)
        try:
            raw = await self._rows.get({"principal_id": principal_id}, document_id)
        except Exception as exc:
            raise _unavailable() from exc
        if raw is None:
            return None
        fields = {
            k: v for k, v in raw.items() if not k.startswith("_") and k not in _STORAGE_FIELDS
        }
        try:
            entry = RevocationEntry.model_validate(fields)
        except ValidationError as exc:
            raise _invalid("revocation entry failed validation") from exc
        if entry.principal_id != principal_id:
            raise _invalid("revocation entry belongs to another principal")
        return entry, raw[ETAG_FIELD]

    async def _write(self, entry: RevocationEntry, etag: str | None) -> bool:
        """Create (``etag=None``) or replace; False when another writer got there first."""
        partition = {"principal_id": entry.principal_id}
        ttl_seconds = None if entry.blocking else self._retention
        try:
            if etag is None:
                await self._rows.insert(partition, _body(entry), ttl_seconds=ttl_seconds)
            else:
                await self._rows.replace(
                    partition, _body(entry), if_match=etag, ttl_seconds=ttl_seconds
                )
        except StaleVersionError:  # includes AlreadyExistsError
            return False
        except Exception as exc:
            raise _unavailable() from exc
        return True

    async def get(self, principal_id: str) -> RevocationEntry | None:
        found = await self._read(principal_id)
        return None if found is None else found[0]

    async def put(self, entry: RevocationEntry) -> RevocationEntry:
        for _ in range(MAX_PUT_ATTEMPTS):
            existing, etag = await self._read(entry.principal_id) or (None, None)
            effective = merge_entries(existing, entry)
            if effective is existing:
                return effective
            if await self._write(effective, etag):
                return effective
        raise _contended()

    async def lift(
        self, principal_id: str, *, lifted_by: str, lifted_at: datetime
    ) -> RevocationEntry:
        for _ in range(MAX_PUT_ATTEMPTS):
            found = await self._read(principal_id)
            if found is None or not found[0].blocking:
                raise no_active_block()
            existing, etag = found
            lifted = lifted_entry(existing, lifted_at=lifted_at, lifted_by=lifted_by)
            if await self._write(lifted, etag):
                return lifted
        raise _contended()
