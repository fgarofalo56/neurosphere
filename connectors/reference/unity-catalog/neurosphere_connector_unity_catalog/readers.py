"""The documented read signals (docs/connectors/verification/unity-catalog.md).

* Governed tag keys: ``system.tags.governed_tags`` (``deleted_at IS NULL``).
* Table and column tags: ``system.information_schema.table_tags`` / ``column_tags``.
* Table lineage: ``system.access.table_lineage`` (last 30 days).

Tag rule (item 1): a ``class.*`` tag is a ``classification`` label (Data Classification writes
these system governed tags); any other GOVERNED tag is a ``tag`` label ``key=value``; ungoverned
tags are ignored. Column tags count for their table. Everything else in a row is dropped here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final, Literal

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.catalog.labels import LabelValue, normalise_asset_ref

from neurosphere_connector_unity_catalog.client import Budget, run_statement
from neurosphere_connector_unity_catalog.queries import (
    COLUMN_TAGS,
    COLUMN_TAGS_COLUMNS,
    GOVERNED_TAGS,
    GOVERNED_TAGS_COLUMNS,
    TABLE_LINEAGE,
    TABLE_LINEAGE_COLUMNS,
    TABLE_TAGS,
    TABLE_TAGS_COLUMNS,
)

__all__ = [
    "CLASSIFICATION_PREFIX",
    "GovernedOutcome",
    "LineageOutcome",
    "TagOutcome",
    "read_governed_keys",
    "read_lineage",
    "read_tags",
    "table_ref",
    "tag_label",
]

CLASSIFICATION_PREFIX: Final = "class."
_SYSTEM: Final = "unity_catalog"
_MAX_TEXT: Final = 256
_CLASSIFICATION: Final[Literal["classification"]] = "classification"
_TAG: Final[Literal["tag"]] = "tag"


def table_ref(catalog: str | None, schema: str | None, table: str | None) -> str | None:
    if not catalog or not schema or not table:
        return None
    return normalise_asset_ref(_SYSTEM, f"{catalog}.{schema}.{table}")


def tag_label(
    name: str | None, value: str | None, governed: frozenset[str] | None
) -> LabelValue | None:
    """The label for one tag assignment, or ``None`` when it is not carried.

    ``governed`` is ``None`` when the governed tag table could not be read: only ``class.*``
    tags are kept then.
    """
    if not name or len(name) > _MAX_TEXT:
        return None
    if name.startswith(CLASSIFICATION_PREFIX):
        return LabelValue(label_kind=_CLASSIFICATION, label_id=name, label_name=name)
    if governed is None or name not in governed:
        return None
    text = f"{name}={value}" if value else name
    if len(text) > _MAX_TEXT:
        return None
    return LabelValue(label_kind=_TAG, label_id=text, label_name=text)


@dataclass(slots=True)
class GovernedOutcome:
    keys: frozenset[str] | None
    reason: str | None = None


@dataclass(slots=True)
class TagOutcome:
    labels: dict[str, dict[tuple[str, str], LabelValue]] = field(default_factory=dict)
    tables: set[str] = field(default_factory=set)
    complete: bool = True
    reason: str | None = None


@dataclass(slots=True)
class LineageOutcome:
    pairs: list[tuple[str, str]] = field(default_factory=list)
    complete: bool = True
    reason: str | None = None


async def read_governed_keys(
    http: httpx.AsyncClient, host: str, warehouse: str, token: SecretValue, budget: Budget
) -> GovernedOutcome:
    found = await run_statement(
        http, host, warehouse, GOVERNED_TAGS, {}, len(GOVERNED_TAGS_COLUMNS), token, budget
    )
    if not found.complete:
        return GovernedOutcome(None, found.reason)
    return GovernedOutcome(frozenset(r[0] for r in found.rows if r[0]))


async def read_tags(
    http: httpx.AsyncClient,
    host: str,
    warehouse: str,
    catalogs: tuple[str, ...],
    governed: frozenset[str] | None,
    token: SecretValue,
    budget: Budget,
) -> TagOutcome:
    """Labels per normalised table reference for every listed catalog (table and column tags)."""
    out = TagOutcome(complete=governed is not None)
    for catalog in catalogs:
        for statement, width, name_at in (
            (TABLE_TAGS, len(TABLE_TAGS_COLUMNS), 3),
            (COLUMN_TAGS, len(COLUMN_TAGS_COLUMNS), 4),
        ):
            found = await run_statement(
                http, host, warehouse, statement, {"catalog": catalog}, width, token, budget
            )
            if not found.complete:
                out.complete, out.reason = False, out.reason or found.reason
            for row in found.rows:
                ref = table_ref(row[0], row[1], row[2])
                if ref is None:
                    continue
                out.tables.add(ref)
                label = tag_label(row[name_at], row[name_at + 1], governed)
                if label is not None:
                    out.labels.setdefault(ref, {})[(label.label_kind, label.label_id)] = label
    return out


async def read_lineage(
    http: httpx.AsyncClient,
    host: str,
    warehouse: str,
    catalogs: tuple[str, ...],
    token: SecretValue,
    budget: Budget,
) -> LineageOutcome:
    """``(upstream, downstream)`` normalised table pairs touching the listed catalogs."""
    out = LineageOutcome()
    seen: dict[tuple[str, str], None] = {}
    for catalog in catalogs:
        found = await run_statement(
            http,
            host,
            warehouse,
            TABLE_LINEAGE,
            {"prefix": f"{catalog}.%"},
            len(TABLE_LINEAGE_COLUMNS),
            token,
            budget,
        )
        if not found.complete:
            out.complete, out.reason = False, out.reason or found.reason
        for source, target in found.rows:
            a = normalise_asset_ref(_SYSTEM, source)
            b = normalise_asset_ref(_SYSTEM, target)
            if a is not None and b is not None and a != b:
                seen[(a, b)] = None
    out.pairs = list(seen)
    return out
