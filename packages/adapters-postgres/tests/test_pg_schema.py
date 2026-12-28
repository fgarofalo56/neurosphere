"""Tables, migrations, the generator and the offline drift check. No database."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from neurosphere_adapters_postgres.errors import SchemaDriftError
from neurosphere_adapters_postgres.schema import __main__ as cli
from neurosphere_adapters_postgres.schema import (
    create_table_sql,
    declared_tables,
    generate_next,
    load_migrations,
    offline_drift,
    table_for,
)
from neurosphere_adapters_postgres.schema.live import _pending
from neurosphere_adapters_postgres.schema.migrations import MANIFEST_NAME, VERSIONS_DIR, checksum
from neurosphere_adapters_postgres.schema.tables import IDENTIFIER
from neurosphere_core.stores.containers import CONTAINERS, ContainerSpec, container_spec

#: Published checksums. A migration that shipped must never change: databases that applied it
#: refuse to start. Add the next line with the next migration; never edit one.
PUBLISHED = {
    1: "eaaa206bc2022f37501f20db4e7711600ea8163c6be141a633431c7f2846b73f",
    2: "06d22b2b6333c5bc20d730246a16cd2567131c17361195f6ac0b497517facf33",
    3: "f03fe9485a5781ef736d9b5e7ab55480cdd94196d8747cac87f90cb9386e0d43",
    4: "2de30542d8217461358c2bbc62f13ccec978ddd6dbe47e9e0880031ac51f9d4f",
    5: "daeae4d8918e73f252e7d57ab132a3d19261862cec6c53e13d9bb38e3c712442",
    6: "55e13c6573d1efd13e754551c95d982d0ba30bd288e96c4f9e38a390224bfaa8",
}
NEW = ContainerSpec("new-things", ("/customer_id", "/domain_id"), "tests", default_ttl=-1)


@pytest.fixture
def versions(tmp_path: Path) -> Path:
    directory = tmp_path / "versions"
    shutil.copytree(VERSIONS_DIR, directory)
    return directory


# --------------------------------------------------------------------------- tables


def test_every_container_has_a_migrated_table() -> None:
    """Fails when ``CONTAINERS`` gains an entry and no migration was generated."""
    sql = "".join(m.sql for m in load_migrations())
    created = re.findall(r'^CREATE TABLE "([a-z0-9_]+)"', sql, re.MULTILINE)
    expected = [spec.name.replace("-", "_") for spec in CONTAINERS] + ["ns_document_migrations"]
    assert sorted(created) == sorted(expected)
    assert offline_drift() == []


@pytest.mark.parametrize("spec", CONTAINERS, ids=lambda s: s.name)
def test_table_shape(spec: ContainerSpec) -> None:
    table = table_for(spec)
    assert IDENTIFIER.fullmatch(table.name)
    paths = tuple(path[1:] for path in spec.partition_key_paths)
    assert table.partition_columns == paths
    assert table.key_columns == (paths if "id" in paths else (*paths, "id"))
    assert table.ttl is (spec.default_ttl is not None)
    sql = create_table_sql(table)
    keys = ", ".join(f'"{c}"' for c in table.key_columns)
    assert f"PRIMARY KEY ({keys})" in sql
    assert sql.count('"id" text') == 1
    assert (f'"{table.name}_expiry_idx"' in sql) is table.ttl
    assert ('"doc" json NOT NULL' in sql) is (spec.name == "audit")
    assert ('"doc" jsonb NOT NULL' in sql) is (spec.name != "audit")


def test_audit_table_is_append_only() -> None:
    sql = create_table_sql(table_for(container_spec("audit")))
    assert 'UNIQUE ("chain_id", "sequence")' in sql
    assert "BEFORE UPDATE OR DELETE" in sql
    assert "BEFORE TRUNCATE" in sql
    assert sql.count("ENABLE ALWAYS TRIGGER") == 2


@pytest.mark.parametrize(
    ("name", "paths"),
    [
        ("Bad", ("/a",)),
        ("a b", ("/a",)),
        ("a;b", ("/a",)),
        ("ok", ("/a/b",)),
        ("ok", ("/A",)),
        ("ok", ("/doc",)),
        ("ok", ("/etag",)),
        ("ok", ("/a", "/a")),
        ("a" * 64, ("/a",)),
    ],
)
def test_names_that_are_not_identifiers_are_refused(name: str, paths: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="container"):
        table_for(ContainerSpec(name, paths, "tests"))


def test_name_collisions_are_refused() -> None:
    specs = (ContainerSpec("a-b", ("/x",), "t"), ContainerSpec("a_b", ("/x",), "t"))
    with pytest.raises(ValueError, match="same table name"):
        declared_tables(specs)
    with pytest.raises(ValueError, match="may not start"):
        declared_tables((ContainerSpec("ns_x", ("/x",), "t"),))


# --------------------------------------------------------------------------- migrations


def test_published_migrations_are_unchanged() -> None:
    assert {m.version: m.checksum for m in load_migrations()} == PUBLISHED


def test_migrations_use_no_schema_name_and_no_if_not_exists() -> None:
    for migration in load_migrations():
        assert "IF NOT EXISTS" not in migration.sql
        assert "neurosphere." not in migration.sql


def test_checksum_ignores_line_endings(versions: Path) -> None:
    assert checksum("a\nb\n") == checksum("a\r\nb\r\n") == checksum("a\rb\r")
    assert checksum("a\nb\n") != checksum("a\nb")
    for path in versions.glob("*.sql"):
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert offline_drift(directory=versions) == []


def test_new_container_is_drift_until_generated(versions: Path) -> None:
    specs = (*CONTAINERS, NEW)
    assert offline_drift(specs, versions) == ["table new_things: no migration creates it"]
    before = (versions / "0001_initial.sql").read_bytes()
    path = generate_next("new_things", specs, versions)
    assert path is not None
    assert path.name == f"{len(PUBLISHED) + 1:04d}_new_things.sql"
    assert offline_drift(specs, versions) == []
    assert generate_next("again", specs, versions) is None
    assert (versions / "0001_initial.sql").read_bytes() == before
    second = load_migrations(versions)[-1]
    assert re.findall(r'CREATE TABLE "(\w+)"', second.sql) == ["new_things"]
    # The shipped containers no longer match: the container was removed again.
    assert offline_drift(CONTAINERS, versions) == ["table new_things: no container declares it"]


def test_changed_container_needs_a_hand_written_migration(versions: Path) -> None:
    changed = ContainerSpec("policy", ("/customer_id", "/domain_id"), "tests")
    specs = tuple(changed if s.name == "policy" else s for s in CONTAINERS)
    assert offline_drift(specs, versions) == [
        "table policy: the container no longer has the migrated shape"
    ]
    with pytest.raises(SchemaDriftError, match="by hand"):
        generate_next("policy", specs, versions)
    # The manifest entry of a hand-written migration records the new shape.
    sql = "ALTER TABLE policy ADD COLUMN domain_id text;\n"
    _append(versions, "policy_domain", sql, {"policy": table_for(changed).shape()})
    assert offline_drift(specs, versions) == []


def test_dropped_container(versions: Path) -> None:
    specs = tuple(s for s in CONTAINERS if s.name != "gateways")
    _append(versions, "drop_gateways", "DROP TABLE gateways;\n", {"gateways": None})
    assert offline_drift(specs, versions) == []


def _append(directory: Path, name: str, sql: str, tables: dict[str, Any]) -> None:
    path = directory / MANIFEST_NAME
    manifest = json.loads(path.read_text(encoding="utf-8"))
    version = len(manifest["migrations"]) + 1
    (directory / f"{version:04d}_{name}.sql").write_text(sql, encoding="utf-8")
    manifest["migrations"].append(
        {"version": version, "name": name, "sha256": checksum(sql), "tables": tables}
    )
    path.write_text(json.dumps(manifest), encoding="utf-8")


def _edit_sql(directory: Path) -> None:
    path = directory / "0001_initial.sql"
    path.write_text(path.read_text(encoding="utf-8") + "-- edited\n", encoding="utf-8")


def _remove_sql(directory: Path) -> None:
    (directory / "0001_initial.sql").unlink()


def _stray_sql(directory: Path) -> None:
    (directory / "0009_stray.sql").write_text("SELECT 1;\n", encoding="utf-8")


def _gap(directory: Path) -> None:
    path = directory / MANIFEST_NAME
    path.write_text(path.read_text(encoding="utf-8").replace('"version": 1', '"version": 2'))


def _manifest_claims_a_table(directory: Path) -> None:
    _append(directory, "claims", "SELECT 1;\n", {"new_things": table_for(NEW).shape()})


def _manifest_omits_a_table(directory: Path) -> None:
    _append(directory, "omits", 'CREATE TABLE "new_things" ();\n', {})


@pytest.mark.parametrize(
    "damage",
    [_edit_sql, _remove_sql, _stray_sql, _gap, _manifest_claims_a_table, _manifest_omits_a_table],
)
def test_damaged_migrations_are_reported(versions: Path, damage: Any) -> None:
    damage(versions)
    assert len(offline_drift((*CONTAINERS, NEW), versions)) == 1
    with pytest.raises(SchemaDriftError) as caught:
        generate_next("next_one", (*CONTAINERS, NEW), versions)
    assert caught.value.reason == "postgres_schema_drift"


def test_applied_migrations_must_be_a_prefix() -> None:
    first = load_migrations()[0]
    row = {"version": 1, "name": first.name, "checksum": first.checksum}
    assert _pending([], [first]) == (first,)
    assert _pending([row], [first]) == ()
    for rows in (
        [row, {"version": 2, "name": "later", "checksum": "x"}],
        [{**row, "name": "other"}],
        [{**row, "checksum": "other"}],
    ):
        with pytest.raises(SchemaDriftError) as caught:
            _pending(rows, [first])
        assert caught.value.reason == "postgres_schema_drift"


# --------------------------------------------------------------------------- command line


def test_check_command(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    assert cli.main(["--check"]) == 0
    assert cli.main([]) == 0
    monkeypatch.setattr(cli, "offline_drift", lambda: ["table x: no migration creates it"])
    capsys.readouterr()
    assert cli.main(["--check"]) == 1
    assert "table x" in capsys.readouterr().err


def test_apply_without_configuration_names_the_settings(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("HOST", "DATABASE", "USER", "PASSWORD", "AUTH"):
        monkeypatch.delenv(f"NS_POSTGRES_{name}", raising=False)
    monkeypatch.setenv("NS_ENV", "local")
    assert cli.main(["--apply"]) == 1
    error = capsys.readouterr().err
    assert "postgres_config" in error
    assert "/host" in error
