"""Versioned, append-only SQL migrations: ``versions/NNNN_name.sql`` plus ``manifest.json``.

The manifest lists every migration with its checksum and the tables it creates, so ``--check`` can
compare ``CONTAINERS`` with the migrations offline. A published migration is never edited: a
database that applied it would refuse the changed checksum. Checksums ignore line endings, because
the repository is checked out on Windows and Linux.

When ``CONTAINERS`` gains an entry, ``--generate NAME`` writes the next file. A changed or removed
container needs a migration written by hand, with its manifest entry: ``tables`` then maps the
table to its new shape, or to ``null`` when it was dropped.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from neurosphere_core.stores.containers import CONTAINERS, ContainerSpec

from neurosphere_adapters_postgres.errors import SchemaDriftError
from neurosphere_adapters_postgres.schema.tables import (
    IDENTIFIER,
    create_table_sql,
    declared_tables,
)

__all__ = [
    "MANIFEST_NAME",
    "VERSIONS_DIR",
    "Migration",
    "checksum",
    "generate_next",
    "load_migrations",
    "offline_drift",
]

VERSIONS_DIR: Final = Path(__file__).resolve().parent / "versions"
MANIFEST_NAME: Final = "manifest.json"
_MANIFEST_VERSION: Final = 1
_CREATED_TABLE: Final = re.compile(r'^CREATE TABLE "([a-z0-9_]+)"', re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Migration:
    """One checked-in migration. ``tables`` maps a table to its shape (``None``: dropped)."""

    version: int
    name: str
    checksum: str
    sql: str
    tables: Mapping[str, Mapping[str, Any] | None]


def checksum(sql: str) -> str:
    """SHA-256 of the text with every line ending read as LF."""
    normalised = sql.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _file_name(version: int, name: str) -> str:
    return f"{version:04d}_{name}.sql"


def _read_manifest(directory: Path) -> list[dict[str, Any]]:
    path = directory / MANIFEST_NAME
    if not path.exists():
        return []
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("manifest_version") != _MANIFEST_VERSION:
        raise SchemaDriftError("the migration manifest has an unknown format")
    return list(manifest["migrations"])


def load_migrations(directory: Path = VERSIONS_DIR) -> tuple[Migration, ...]:
    """Every migration in order. ``SchemaDriftError`` when a file and the manifest disagree."""
    loaded: list[Migration] = []
    for position, entry in enumerate(_read_manifest(directory), start=1):
        file_name = _file_name(entry["version"], entry["name"])
        if entry["version"] != position:
            raise SchemaDriftError(f"migration versions are not contiguous at {file_name}")
        path = directory / file_name
        if not path.is_file():
            raise SchemaDriftError(f"migration file {file_name} is missing")
        sql = path.read_text(encoding="utf-8")
        if checksum(sql) != entry["sha256"]:
            raise SchemaDriftError(f"migration file {file_name} does not match its checksum")
        if not set(_CREATED_TABLE.findall(sql)) <= set(entry["tables"]):
            raise SchemaDriftError(f"the manifest omits a table that {file_name} creates")
        loaded.append(
            Migration(entry["version"], entry["name"], entry["sha256"], sql, entry["tables"])
        )
    known = {_file_name(m.version, m.name) for m in loaded}
    stray = sorted(p.name for p in directory.glob("*.sql") if p.name not in known)
    if stray:
        raise SchemaDriftError(f"migration files missing from the manifest: {', '.join(stray)}")
    return tuple(loaded)


def _migrated_shapes(migrations: Iterable[Migration]) -> dict[str, Mapping[str, Any]]:
    """Table shapes after every migration, taken from the manifest."""
    shapes: dict[str, Mapping[str, Any]] = {}
    for migration in migrations:
        created = set(_CREATED_TABLE.findall(migration.sql))
        for table, shape in migration.tables.items():
            if shape is None:
                shapes.pop(table, None)
            elif table in shapes or table in created:
                shapes[table] = shape
            else:
                raise SchemaDriftError(
                    f"the manifest lists table {table}, which migration {migration.version} "
                    "does not create"
                )
    return shapes


def offline_drift(
    specs: Iterable[ContainerSpec] = CONTAINERS, directory: Path = VERSIONS_DIR
) -> list[str]:
    """Differences between the containers and the migrations; empty means no drift."""
    try:
        migrated = _migrated_shapes(load_migrations(directory))
    except SchemaDriftError as exc:
        return [str(exc)]
    expected = {t.name: t.shape() for t in declared_tables(specs)}
    problems = [
        f"table {t}: no migration creates it" for t in sorted(expected.keys() - migrated.keys())
    ]
    problems += [
        f"table {t}: no container declares it" for t in sorted(migrated.keys() - expected.keys())
    ]
    problems += [
        f"table {t}: the container no longer has the migrated shape"
        for t in sorted(expected.keys() & migrated.keys())
        if expected[t] != migrated[t]
    ]
    return problems


def generate_next(
    name: str,
    specs: Iterable[ContainerSpec] = CONTAINERS,
    directory: Path = VERSIONS_DIR,
) -> Path | None:
    """Write the migration that creates the tables of new containers; ``None`` when none is new.

    Refuses when an existing table changed shape: that needs ``ALTER`` statements and a decision
    about existing rows, so it is written by hand.
    """
    if IDENTIFIER.fullmatch(name) is None:
        raise SchemaDriftError("a migration name is lower-case letters, digits and underscores")
    migrations = load_migrations(directory)
    migrated = _migrated_shapes(migrations)
    tables = declared_tables(specs)
    changed = [t.name for t in tables if t.name in migrated and migrated[t.name] != t.shape()]
    if changed:
        raise SchemaDriftError(f"write this migration by hand, tables changed: {sorted(changed)}")
    new = [t for t in tables if t.name not in migrated]
    if not new:
        return None
    version = len(migrations) + 1
    header = (
        f"-- {_file_name(version, name)}: generated by\n"
        f"--   python -m neurosphere_adapters_postgres.schema --generate {name}\n"
        "-- Append-only. Never edit a published migration; add the next one.\n\n"
    )
    sql = header + "\n".join(create_table_sql(t) for t in new)
    entry = {
        "version": version,
        "name": name,
        "sha256": checksum(sql),
        "tables": {t.name: t.shape() for t in new},
    }
    manifest = {
        "manifest_version": _MANIFEST_VERSION,
        "migrations": [*_read_manifest(directory), entry],
    }
    path = directory / _file_name(version, name)
    path.write_text(sql, encoding="utf-8", newline="\n")
    (directory / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return path
