"""PostgreSQL schema: tables derived from ``CONTAINERS`` and the append-only SQL migrations.

* ``tables``: :func:`table_for` and the DDL of one container.
* ``migrations``: the checked-in ``versions/`` files, the offline drift check and the generator.
* ``live``: :func:`apply_migrations` and :func:`verify_schema` against a database.
* ``documents``: the operator-only document-migration stores. Import it directly.

``python -m neurosphere_adapters_postgres.schema [--check|--apply|--generate NAME]``.
"""

from neurosphere_adapters_postgres.schema.live import apply_migrations, verify_schema
from neurosphere_adapters_postgres.schema.migrations import (
    Migration,
    generate_next,
    load_migrations,
    offline_drift,
)
from neurosphere_adapters_postgres.schema.tables import (
    DOCUMENT_LEDGER,
    PgTable,
    create_table_sql,
    declared_tables,
    table_for,
)

__all__ = [
    "DOCUMENT_LEDGER",
    "Migration",
    "PgTable",
    "apply_migrations",
    "create_table_sql",
    "declared_tables",
    "generate_next",
    "load_migrations",
    "offline_drift",
    "table_for",
    "verify_schema",
]
