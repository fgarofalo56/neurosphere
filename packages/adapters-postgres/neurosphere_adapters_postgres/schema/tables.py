"""One table per container: names, key columns and DDL derived from ``ContainerSpec``.

Columns: the partition columns, ``id``, ``doc jsonb``, ``etag text`` and ``expires_at``; primary
key (partition columns, ``id``). A container partitioned on ``/id`` has one ``id`` column that is
both. Nothing here needs a PostgreSQL feature newer than 18.

``audit`` is different (PRP-89 clarification 5). ``doc`` is ``json``: ``jsonb`` reorders keys and
refuses ``U+0000``, and the hash chain must verify from what was stored. ``sequence`` is extracted
and unique per chain, and triggers refuse UPDATE, DELETE and TRUNCATE for every role that does not
drop or disable them. The table owner can still do that, so the hash chain stays the tamper check.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Final

from neurosphere_core.stores.containers import CONTAINERS, ContainerSpec

__all__ = [
    "APPEND_ONLY_CONTAINERS",
    "AUDIT_TRIGGERS",
    "DOCUMENT_LEDGER",
    "IDENTIFIER",
    "INTERNAL_PREFIX",
    "PgTable",
    "create_table_sql",
    "declared_tables",
    "table_for",
]

#: Use with ``fullmatch``: no quotes, upper case, whitespace or trailing newline can pass.
IDENTIFIER: Final = re.compile(r"[a-z][a-z0-9_]{0,62}")
#: Tables this package owns; no container may use the prefix.
INTERNAL_PREFIX: Final = "ns_"
APPEND_ONLY_CONTAINERS: Final = frozenset({"audit"})
AUDIT_TRIGGERS: Final = ("ns_audit_no_change", "ns_audit_no_truncate")
_RESERVED_COLUMNS: Final = frozenset({"doc", "etag", "expires_at", "sequence"})

#: Ledger of the document-migration runner. Cosmos has no declared container for it either, so it
#: is internal to this package.
DOCUMENT_LEDGER: Final = ContainerSpec(
    "ns_document_migrations", ("/id",), "neurosphere_adapters_postgres.schema.documents"
)

#: Expression indexes: container -> (suffix, fields, field that must be present). The catalog
#: engine looks up refs and aliases across the domains of one customer
#: (``ScopeFilter.domains=None``), which no primary key prefix serves.
_SCOPE_INDEXES: Final[dict[str, tuple[tuple[str, tuple[str, ...], str | None], ...]]] = {
    "catalog": (
        ("scope_ref", ("customer_id", "cloud", "doc_type", "ref"), None),
        ("scope_alias", ("customer_id", "cloud", "alias_value"), "alias_value"),
    )
}


@dataclass(frozen=True, slots=True)
class PgTable:
    """The table of one container."""

    name: str
    container: str
    partition_columns: tuple[str, ...]
    ttl: bool = False
    default_ttl: int | None = None
    """Seconds applied to a write that names no TTL; ``None`` when there is no default."""
    append_only: bool = False

    @property
    def key_columns(self) -> tuple[str, ...]:
        """Primary key: the partition columns and ``id``, which appears once."""
        if "id" in self.partition_columns:
            return self.partition_columns
        return (*self.partition_columns, "id")

    def shape(self) -> dict[str, Any]:
        """What the DDL depends on; recorded in the migration manifest."""
        return {
            "partition_columns": list(self.partition_columns),
            "ttl": self.ttl,
            "append_only": self.append_only,
        }


def table_for(spec: ContainerSpec) -> PgTable:
    """The table of ``spec``. ``ValueError`` when a name is not a plain lower-case identifier."""
    name = spec.name.replace("-", "_")
    columns = tuple(path.removeprefix("/") for path in spec.partition_key_paths)
    for identifier in (name, *columns):
        if IDENTIFIER.fullmatch(identifier) is None:
            raise ValueError(f"container {spec.name!r} does not map to plain SQL identifiers")
    if len(set(columns)) != len(columns) or _RESERVED_COLUMNS & set(columns):
        raise ValueError(f"container {spec.name!r} has a repeated or reserved partition column")
    default = spec.default_ttl
    return PgTable(
        name=name,
        container=spec.name,
        partition_columns=columns,
        ttl=default is not None,
        default_ttl=default if default is not None and default > 0 else None,
        append_only=spec.name in APPEND_ONLY_CONTAINERS,
    )


def declared_tables(specs: Iterable[ContainerSpec] = CONTAINERS) -> tuple[PgTable, ...]:
    """Every table the migrations must create: one per container plus the internal ledger."""
    containers = tuple(specs)
    for spec in containers:
        if spec.name.startswith(INTERNAL_PREFIX):
            raise ValueError(f"container names may not start with {INTERNAL_PREFIX!r}")
    tables = tuple(table_for(spec) for spec in (*containers, DOCUMENT_LEDGER))
    if len({t.name for t in tables}) != len(tables):
        raise ValueError("two containers map to the same table name")
    return tables


def _columns(names: Iterable[str]) -> str:
    return ", ".join(f'"{name}"' for name in names)


def create_table_sql(table: PgTable) -> str:
    """The DDL of ``table`` and its indexes, for a migration file or a throwaway test table."""
    body = [f'"{c}" text NOT NULL CHECK ("{c}" <> \'\')' for c in table.key_columns]
    if table.append_only:
        body += ['"sequence" bigint NOT NULL', '"doc" json NOT NULL']
    else:
        body.append('"doc" jsonb NOT NULL CHECK (jsonb_typeof("doc") = \'object\')')
    body.append('"etag" text NOT NULL')
    never_expires = ' CHECK ("expires_at" IS NULL)' if table.append_only else ""
    body.append(f'"expires_at" timestamptz NULL{never_expires}')
    body.append(f"PRIMARY KEY ({_columns(table.key_columns)})")
    if table.append_only:
        body.append(f"UNIQUE ({_columns((*table.partition_columns, 'sequence'))})")
    statements = [f'CREATE TABLE "{table.name}" (\n    ' + ",\n    ".join(body) + "\n);"]
    if table.ttl:
        statements.append(
            f'CREATE INDEX "{table.name}_expiry_idx" ON "{table.name}" ("expires_at")'
            ' WHERE "expires_at" IS NOT NULL;'
        )
    for suffix, fields, present in _SCOPE_INDEXES.get(table.container, ()):
        expressions = ", ".join(f"(\"doc\" -> '{f}')" for f in fields)
        where = f" WHERE (\"doc\" -> '{present}') IS NOT NULL" if present else ""
        statements.append(
            f'CREATE INDEX "{table.name}_{suffix}_idx" ON "{table.name}" ({expressions}){where};'
        )
    if table.append_only:
        statements.append(_append_only_triggers(table))
    return "\n".join(statements) + "\n"


def _append_only_triggers(table: PgTable) -> str:
    """Statement-level triggers: they fire even when no row matches. ``ENABLE ALWAYS`` keeps them
    on in sessions that set ``session_replication_role`` to ``replica``.
    """
    function = f"ns_{table.name}_refuse_change"
    change, truncate = AUDIT_TRIGGERS
    return f"""CREATE FUNCTION "{function}"() RETURNS trigger LANGUAGE plpgsql AS $body$
BEGIN
    RAISE EXCEPTION 'this table is append-only' USING ERRCODE = 'insufficient_privilege';
END
$body$;
CREATE TRIGGER "{change}" BEFORE UPDATE OR DELETE ON "{table.name}"
    FOR EACH STATEMENT EXECUTE FUNCTION "{function}"();
CREATE TRIGGER "{truncate}" BEFORE TRUNCATE ON "{table.name}"
    FOR EACH STATEMENT EXECUTE FUNCTION "{function}"();
ALTER TABLE "{table.name}" ENABLE ALWAYS TRIGGER "{change}";
ALTER TABLE "{table.name}" ENABLE ALWAYS TRIGGER "{truncate}";"""
