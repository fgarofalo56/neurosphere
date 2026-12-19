"""The fixed read statements (PRP-121 criterion 2: no generated SQL).

Every statement is a constant with an explicit column list; the only inputs are bound named
parameters (``:catalog``, ``:prefix``), never string formatting. Rows are read by the position of
the select list, so a column Databricks adds to a system table later changes nothing.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "ALL_STATEMENTS",
    "COLUMN_TAGS",
    "COLUMN_TAGS_COLUMNS",
    "GOVERNED_TAGS",
    "GOVERNED_TAGS_COLUMNS",
    "LINEAGE_WINDOW_DAYS",
    "TABLE_LINEAGE",
    "TABLE_LINEAGE_COLUMNS",
    "TABLE_TAGS",
    "TABLE_TAGS_COLUMNS",
]

LINEAGE_WINDOW_DAYS: Final = 30

GOVERNED_TAGS_COLUMNS: Final = ("tag_key",)
GOVERNED_TAGS: Final = "SELECT tag_key FROM system.tags.governed_tags WHERE deleted_at IS NULL"

TABLE_TAGS_COLUMNS: Final = ("catalog_name", "schema_name", "table_name", "tag_name", "tag_value")
TABLE_TAGS: Final = (
    "SELECT catalog_name, schema_name, table_name, tag_name, tag_value "
    "FROM system.information_schema.table_tags WHERE catalog_name = :catalog"
)

COLUMN_TAGS_COLUMNS: Final = (
    "catalog_name",
    "schema_name",
    "table_name",
    "column_name",
    "tag_name",
    "tag_value",
)
COLUMN_TAGS: Final = (
    "SELECT catalog_name, schema_name, table_name, column_name, tag_name, tag_value "
    "FROM system.information_schema.column_tags WHERE catalog_name = :catalog"
)

TABLE_LINEAGE_COLUMNS: Final = ("source_table_full_name", "target_table_full_name")
TABLE_LINEAGE: Final = (
    "SELECT DISTINCT source_table_full_name, target_table_full_name "
    "FROM system.access.table_lineage "
    "WHERE event_time >= current_timestamp() - INTERVAL 30 DAYS "
    "AND source_table_full_name IS NOT NULL AND target_table_full_name IS NOT NULL "
    "AND (source_table_full_name LIKE :prefix OR target_table_full_name LIKE :prefix)"
)

ALL_STATEMENTS: Final = (GOVERNED_TAGS, TABLE_TAGS, COLUMN_TAGS, TABLE_LINEAGE)
