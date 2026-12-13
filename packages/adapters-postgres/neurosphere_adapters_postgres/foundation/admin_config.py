"""``PostgresAdminConfigRepository``: the versioned ``admin_config`` store (PRP-89 item 4).

Validation, versions and preconditions live in ``AdminConfigStoreBase``; this module supplies the
four storage primitives. The stored document is the row ``CosmosAdminConfigRepository`` writes
(``id`` is ``<kind>:<config id>``, the configuration under ``document`` without its etag), and
``tests/conformance/documents_security/test_admin_config_conformance_memory.py`` pins that. The
row etag is the contract ``etag``.

Errors have the Cosmos store's reasons: ``admin_config_exists``, ``admin_config_modified``,
``admin_config_document_invalid`` (a stored row that fails validation, or whose ``id`` column is
not the id in its document) and ``admin_config_unavailable`` for every database failure, with the
specific one as its cause. One difference: a string with ``U+0000`` is refused as
``invalid_schema``, because ``jsonb`` cannot hold it.

Importing ``neurosphere_core.admin`` loads its Cosmos module as well; nothing here uses it.
"""

from __future__ import annotations

import builtins
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Final

from neurosphere_contracts.admin.v1.admin_config_document import AdminConfigDocument
from neurosphere_core.admin.models import ADMIN_CONFIG_CONTAINER, CloudName
from neurosphere_core.admin.store import (
    AdminConfigStoreBase,
    Clock,
    admin_config_exists,
    admin_config_modified,
    admin_config_unavailable,
)
from neurosphere_core.errors import (
    DependencyTransientError,
    InvalidSchemaError,
    NeuroSphereError,
    NotFoundError,
    StaleVersionError,
)
from pydantic import ValidationError

from neurosphere_adapters_postgres.collection import ETAG_FIELD, PgCollection, PgQuery

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PostgresAdminConfigRepository"]

#: ``neurosphere_core.admin.cosmos_store.ADMIN_CONFIG_DOC_TYPE``; a test pins the two.
_DOC_TYPE: Final = "admin_config"

#: ``PgCollection`` returns documents without their key columns, so a list asks for this as well.
#: Writes keep the two ids equal: a row found here was changed outside this store.
_HAS_MOVED_ROW: Final = (
    'SELECT EXISTS (SELECT 1 FROM "admin_config" WHERE "customer_id" = $1::text'
    " AND \"doc\" ->> 'doc_type' = $2::text AND \"doc\" ->> 'kind' = $3::text"
    ' AND "doc" ->> \'id\' IS DISTINCT FROM "id")'
)


def _item_id(kind: str, config_id: str) -> str:
    """A configuration id is unique per customer and kind, a row id per customer."""
    return f"{kind}:{config_id}"


@contextmanager
def _database_errors() -> Iterator[None]:
    """Database failures as ``admin_config_unavailable``; answers about the document pass."""
    try:
        yield
    except (StaleVersionError, NotFoundError, InvalidSchemaError):
        raise
    except NeuroSphereError as exc:
        raise admin_config_unavailable() from exc


def _invalid_row() -> DependencyTransientError:
    return DependencyTransientError(
        "admin configuration document failed validation",
        reason="admin_config_document_invalid",
        upstream_invalid=True,
    )


def _from_row(row: Mapping[str, Any], customer_id: str) -> AdminConfigDocument:
    document = row.get("document")
    if not isinstance(document, Mapping):
        raise _invalid_row()
    try:
        parsed = AdminConfigDocument.model_validate({**document, "etag": row[ETAG_FIELD]})
    except ValidationError:  # its text holds the rejected values
        raise _invalid_row() from None
    if (
        parsed.customer_id.root != customer_id
        or row.get("customer_id") != customer_id
        or row.get("id") != _item_id(parsed.kind.root, parsed.id.root)
    ):
        raise _invalid_row()
    return parsed


def _to_row(document: AdminConfigDocument) -> dict[str, Any]:
    # Explicit nulls stay: some contract fields are required but nullable.
    return {
        "id": _item_id(document.kind.root, document.id.root),
        "doc_type": _DOC_TYPE,
        "customer_id": document.customer_id.root,
        "kind": document.kind.root,
        "status": document.status,
        "document": document.model_dump(mode="json", exclude={"etag"}),
    }


class PostgresAdminConfigRepository(AdminConfigStoreBase):
    """``neurosphere_core.admin.store.AdminConfigRepository`` on one ``PgDatabase``."""

    def __init__(
        self, db: PgDatabase, *, cloud: CloudName | None = None, clock: Clock | None = None
    ) -> None:
        super().__init__(cloud=cloud, clock=clock)
        self._db = db
        self._rows = PgCollection(
            db, ADMIN_CONFIG_CONTAINER, fields=("id", "doc_type", "kind", "status")
        )

    async def _read(
        self, customer_id: str, kind: str, config_id: str
    ) -> AdminConfigDocument | None:
        item_id = _item_id(kind, config_id)
        with _database_errors():
            row = await self._rows.get({"customer_id": customer_id}, item_id)
        if row is None or row.get("doc_type") != _DOC_TYPE:
            return None
        if row.get("id") != item_id:
            raise _invalid_row()
        return _from_row(row, customer_id)

    async def _insert(self, document: AdminConfigDocument) -> AdminConfigDocument:
        customer_id = document.customer_id.root
        try:
            with _database_errors():
                row = await self._rows.insert({"customer_id": customer_id}, _to_row(document))
        except StaleVersionError:  # AlreadyExistsError
            raise admin_config_exists() from None
        return _from_row(row, customer_id)

    async def _replace(
        self, document: AdminConfigDocument, *, if_match: str
    ) -> AdminConfigDocument:
        customer_id = document.customer_id.root
        try:
            with _database_errors():
                row = await self._rows.replace(
                    {"customer_id": customer_id}, _to_row(document), if_match=if_match
                )
        except (StaleVersionError, NotFoundError) as exc:
            raise admin_config_modified() from exc
        return _from_row(row, customer_id)

    async def _scan(
        self, customer_id: str, kind: str, *, include_retired: bool, limit: int
    ) -> builtins.list[AdminConfigDocument]:
        match = [("doc_type", _DOC_TYPE), ("kind", kind)]
        if not include_retired:
            match.append(("status", "active"))
        query = PgQuery(limit=limit, eq=tuple(match), order="id")
        with _database_errors():
            rows = await self._rows.query({"customer_id": customer_id}, query)
            async with self._db.connection() as connection:
                moved = await connection.fetchval(_HAS_MOVED_ROW, customer_id, _DOC_TYPE, kind)
        if moved:
            raise _invalid_row()
        return [_from_row(row, customer_id) for row in rows]
