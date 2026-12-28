"""``StatementBuilder`` and the refusals of ``PgCollection``. No database.

``SAMPLES`` covers every public template; ``test_every_template_is_enumerated`` fails when a new
one is added without a sample, so none can skip the partition assertions.
"""

from __future__ import annotations

import ast
import inspect
import re
from collections.abc import Callable
from typing import Any

import pytest
from neurosphere_adapters_postgres import collection as module
from neurosphere_adapters_postgres.collection import (
    MAX_PARTITIONS,
    MAX_QUERY_LIMIT,
    PgCollection,
    PgQuery,
    Statement,
    StatementBuilder,
)
from neurosphere_adapters_postgres.schema.tables import PgTable, declared_tables, table_for
from neurosphere_core.catalog.repo.backend import FIELDS
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.stores.containers import ContainerSpec, container_spec

TABLES = [t for t in declared_tables() if not t.append_only]
ETAG = "etag-value"
HOSTILE = [
    "x'; DROP TABLE policy; --",
    'status" = "status',
    "status' OR '1'='1",
    "$1",
    "doc",
    "Status",
    "status ",
    "status" + chr(10),
    "st" + chr(0) + "atus",
    "a.b",
    "",
    "é",
]

Template = Callable[[StatementBuilder, dict[str, str], dict[str, Any]], Statement]
FULL_QUERY = PgQuery(
    limit=7,
    eq=(("status", "open"), ("gone", None)),
    any_of=(("kind", ("a", "b")),),
    either=(("status", "x"), ("kind", "y")),
    order="kind",
    after="m",
)
SAMPLES: dict[str, Template] = {
    "get": lambda b, p, d: b.get(p, d["id"]),
    "get_for_update": lambda b, p, d: b.get_for_update(p, d["id"]),
    "insert": lambda b, p, d: b.insert(p, d),
    "upsert": lambda b, p, d: b.upsert(p, d),
    "replace": lambda b, p, d: b.replace(p, d, if_match=ETAG),
    "delete": lambda b, p, d: b.delete(p, d["id"], if_match=ETAG),
    "query": lambda b, p, d: b.query(p, FULL_QUERY),
    "query_partitions": lambda b, p, d: b.query_partitions([p, p], FULL_QUERY),
    "count": lambda b, p, d: b.count(p, FULL_QUERY),
}
#: Each has its own test: they do not bind every partition column.
CROSS_PARTITION = {"query_across_partitions", "query_customer", "query_everything"}
NOT_TEMPLATES = {"partition_values"}


def _builder(table: PgTable) -> StatementBuilder:
    return StatementBuilder(table, {"status", "kind", "gone"})


def _key(table: PgTable) -> tuple[dict[str, str], dict[str, Any]]:
    partition = {c: f"value-of-{c}" for c in table.partition_columns}
    document: dict[str, Any] = {"id": "doc-1", **partition, "body": {"n": 1}}
    return partition, document


class NoDatabase:
    """Fails the test when a refused call reaches for a connection."""

    def connection(self) -> Any:
        raise AssertionError("a connection was requested")


def _collection(container: str = "reports", **kwargs: Any) -> PgCollection:
    db: Any = NoDatabase()
    return PgCollection(db, container, fields=("status", "kind"), **kwargs)


# --------------------------------------------------------------------------- templates


def test_every_template_is_enumerated() -> None:
    public = {
        name
        for name, _ in inspect.getmembers(StatementBuilder, inspect.isfunction)
        if not name.startswith("_")
    }
    assert public == set(SAMPLES) | CROSS_PARTITION | NOT_TEMPLATES


def test_sql_is_written_only_in_the_builder() -> None:
    """Operations run ``Statement`` objects; no SQL text exists outside ``StatementBuilder``."""
    tree = ast.parse(inspect.getsource(module))
    sql = re.compile(r"(SELECT|INSERT INTO|UPDATE|DELETE FROM) ")
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name != "StatementBuilder":
            texts = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant)]
            assert not [t for t in texts if isinstance(t, str) and sql.search(t)], node.name


@pytest.mark.parametrize("table", TABLES, ids=lambda t: t.name)
@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_template_binds_every_partition_value(table: PgTable, name: str) -> None:
    partition, document = _key(table)
    document_id = partition.get("id", "doc-1")
    document["id"] = document_id
    statement = SAMPLES[name](_builder(table), partition, document)
    sql, args = statement.sql, statement.args

    for position, column in enumerate(table.partition_columns, start=1):
        value = partition[column]
        if name == "query_partitions":
            assert args[position - 1] == [value, value]
            assert f"${position}::text[]" in sql
        else:
            assert args[position - 1] == value
        if name in ("insert", "upsert"):
            names, values = re.findall(r"\(([^()]*)\)", sql)[0], sql.split("VALUES (")[1]
            assert names.split(", ")[position - 1] == f'"{column}"'
            assert values.split(", ")[position - 1] == f"${position}"
        elif name != "query_partitions":
            # A WITH statement touches the table twice; each reference is bound.
            references = sql.count(f'FROM "{table.name}" AS t') + sql.count(
                f'UPDATE "{table.name}" AS t'
            )
            assert references >= 1
            assert sql.count(f't."{column}" = ${position}') == references
    if name == "query_partitions":
        columns = ", ".join(f't."{c}"' for c in table.partition_columns)
        assert f"({columns}) IN (SELECT * FROM unnest(" in sql  # noqa: S608

    # Nothing the caller passed is in the text, and every bound value is used.
    for literal in (*partition.values(), document_id, ETAG):
        assert literal not in sql
    assert {int(n) for n in re.findall(r"\$(\d+)", sql)} == set(range(1, len(args) + 1))


@pytest.mark.parametrize("name", sorted(set(SAMPLES) - {"upsert"}))
def test_template_ignores_expired_rows(name: str) -> None:
    table = table_for(container_spec("revocations"))
    partition, document = _key(table)
    sql = SAMPLES[name](_builder(table), partition, document).sql
    expired = 't."expires_at" <= statement_timestamp()'
    live = '(t."expires_at" IS NULL OR t."expires_at" > statement_timestamp())'
    assert (expired if name == "insert" else live) in sql


def test_templates_do_not_depend_on_values() -> None:
    table = table_for(container_spec("policy"))
    builder = _builder(table)
    for name, build in SAMPLES.items():
        texts = {
            build(builder, {"customer_id": c}, {"id": i, "customer_id": c}).sql
            for c, i in (("a", "1"), ("b'; --", '"'), ("é" * 50, "$9"))
        }
        assert len(texts) == 1, name


def test_the_cross_partition_template_binds_cloud_and_customer() -> None:
    builder = _builder(table_for(container_spec("catalog")))
    statement = builder.query_across_partitions(
        cloud="commercial", customer_id="cust-a", query=FULL_QUERY
    )
    assert statement.args[:2] == ("cust-a", "commercial")
    assert "(t.\"doc\" -> 'customer_id') = $1::jsonb" in statement.sql
    assert "(t.\"doc\" -> 'cloud') = $2::jsonb" in statement.sql
    assert "cust-a" not in statement.sql


def test_the_customer_wide_template_binds_the_customer() -> None:
    builder = _builder(table_for(container_spec("interaction_index")))
    statement = builder.query_customer("cust-a", FULL_QUERY)
    assert statement.args[0] == "cust-a"
    assert 'WHERE t."customer_id" = $1 AND ' in statement.sql
    assert "cust-a" not in statement.sql
    with pytest.raises(ValueError, match="not partitioned by customer"):
        _builder(table_for(container_spec("price_snapshots"))).query_customer("a", FULL_QUERY)
    with pytest.raises(InvalidSchemaError):
        builder.query_customer("", FULL_QUERY)


@pytest.mark.parametrize("method", ["query_customer", "query_everything"])
async def test_a_wider_read_is_refused_unless_the_collection_opts_in(method: str) -> None:
    collection = _collection("interaction_index")
    with pytest.raises(ValueError, match="cross-partition"):
        if method == "query_customer":
            await collection.query_customer("a", FULL_QUERY)
        else:
            await collection.query_everything(FULL_QUERY)


def test_range_containment_and_keyset_values_are_bound() -> None:
    builder = _builder(table_for(container_spec("policy")))
    hostile = "x'; DROP TABLE policy; --"
    query = PgQuery(
        limit=3,
        compare=(("kind", ">=", hostile),),
        present=("status",),
        contains=(("kind", [hostile]),),
        order="status",
        after_key=(hostile, hostile),
    )
    statement = builder.query({"customer_id": "a"}, query)
    assert hostile not in statement.sql
    assert statement.args.count(hostile) == 3 and [hostile] in statement.args
    assert "(t.\"doc\" -> 'kind') @> $" in statement.sql
    for bad in ("DROP", "status' --"):
        with pytest.raises(ValueError, match="allowlisted"):
            builder.query({"customer_id": "a"}, PgQuery(limit=1, compare=((bad, "<", "v"),)))
    with pytest.raises(ValueError, match="comparison"):
        PgQuery(limit=1, compare=(("kind", "=1 OR", "v"),))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="requires order"):
        PgQuery(limit=1, after_key=("a", "b"))


def test_text_order_uses_the_c_collation() -> None:
    builder = _builder(table_for(container_spec("policy")))
    ascending = builder.query({"customer_id": "a"}, PgQuery(limit=1, order="kind", after="m")).sql
    key = '(t."doc" ->> \'kind\') COLLATE "C"'
    assert f"{key} > $2::text" in ascending
    assert f'ORDER BY {key} ASC, t."id" COLLATE "C" ASC' in ascending
    query = PgQuery(limit=1, order="kind", after="m", descending=True)
    descending = builder.query({"customer_id": "a"}, query).sql
    assert f"{key} < $2::text" in descending
    assert f'ORDER BY {key} DESC, t."id" COLLATE "C" DESC' in descending


def test_every_write_has_a_new_quoted_etag() -> None:
    builder = _builder(table_for(container_spec("policy")))
    partition, document = {"customer_id": "c"}, {"id": "a", "customer_id": "c"}
    values: list[Any] = []
    for _ in range(50):
        values += builder.insert(partition, document).args
        values += builder.upsert(partition, document).args
        values += builder.replace(partition, document, if_match=ETAG).args
    etags = [v for v in values if isinstance(v, str) and re.fullmatch('"[0-9a-f]{32}"', v)]
    assert len(etags) == len(set(etags)) == 150


# --------------------------------------------------------------------------- refusals


BAD_PARTITIONS: list[Any] = [
    {},
    None,
    "cust-a",
    {"customer_id": "a"},
    {"domain_id": "d"},
    {"customer_id": "a", "domain_id": ""},
    {"customer_id": "", "domain_id": "d"},
    {"customer_id": None, "domain_id": "d"},
    {"customer_id": 5, "domain_id": "d"},
    {"customer_id": ["a", "b"], "domain_id": "d"},
    {"customer_id": "a" + chr(0), "domain_id": "d"},
    {"customer_id": chr(0xD800), "domain_id": "d"},
    {"customer_id": "a", "domain_id": "d", "extra": "x"},
    {"customer_id": "a", "domain_id": "d", "id": "x"},
]


@pytest.mark.parametrize("partition", BAD_PARTITIONS, ids=ascii)
async def test_a_bad_partition_is_refused_before_any_connection(partition: Any) -> None:
    rows = _collection()
    document = {"id": "r1", "customer_id": "a", "domain_id": "d"}
    query = PgQuery(limit=1)
    calls: list[Callable[[], Any]] = [
        lambda: rows.get(partition, "r1"),
        lambda: rows.insert(partition, document),
        lambda: rows.replace(partition, document, if_match=ETAG),
        lambda: rows.upsert(partition, document),
        lambda: rows.delete(partition, "r1"),
        lambda: rows.query(partition, query),
        lambda: rows.query_partitions([partition], query),
        lambda: rows.query_partitions([{"customer_id": "a", "domain_id": "d"}, partition], query),
    ]
    for call in calls:
        with pytest.raises(InvalidSchemaError) as caught:
            await call()
        assert caught.value.reason == "postgres_partition_required"
    with pytest.raises(InvalidSchemaError):
        async with rows.transaction(partition):
            pytest.fail("the transaction started")


async def test_partition_list_bounds() -> None:
    rows = _collection()
    one = {"customer_id": "a", "domain_id": "d"}
    for partitions in ([], [one] * (MAX_PARTITIONS + 1)):
        with pytest.raises(InvalidSchemaError):
            await rows.query_partitions(partitions, PgQuery(limit=1))


@pytest.mark.parametrize(
    "fields",
    [
        {"customer_id": "b", "domain_id": "d"},
        {"customer_id": "a", "domain_id": "d2"},
        {"customer_id": "a"},
        {"customer_id": "a", "domain_id": None},
    ],
    ids=["other-customer", "other-domain", "missing", "null"],
)
async def test_a_document_of_another_partition_is_refused(fields: dict[str, Any]) -> None:
    rows = _collection()
    partition = {"customer_id": "a", "domain_id": "d"}
    document = {"id": "r1", **fields}
    for call in (
        lambda: rows.insert(partition, document),
        lambda: rows.upsert(partition, document),
        lambda: rows.replace(partition, document, if_match=ETAG),
    ):
        with pytest.raises(InvalidSchemaError):
            await call()


@pytest.mark.parametrize("bad", ["", None, 5, "a" + chr(0)], ids=ascii)
async def test_a_bad_id_is_refused(bad: Any) -> None:
    rows = _collection()
    partition = {"customer_id": "a", "domain_id": "d"}
    with pytest.raises(InvalidSchemaError):
        await rows.get(partition, bad)
    with pytest.raises(InvalidSchemaError):
        await rows.insert(partition, {"id": bad, **partition})


async def test_a_container_partitioned_on_id_needs_the_same_id() -> None:
    rows = _collection("mcp_servers")
    assert rows.table.key_columns == ("id",)
    with pytest.raises(InvalidSchemaError):
        await rows.get({"id": "a"}, "b")
    with pytest.raises(InvalidSchemaError):
        await rows.insert({"id": "a"}, {"id": "b"})


@pytest.mark.parametrize("name", HOSTILE, ids=ascii)
def test_hostile_field_names_are_refused(name: str) -> None:
    builder = _builder(table_for(container_spec("policy")))
    partition = {"customer_id": "a"}
    queries = [
        PgQuery(limit=1, eq=((name, "x"),)),
        PgQuery(limit=1, eq=((name, None),)),
        PgQuery(limit=1, any_of=((name, ("x",)),)),
        PgQuery(limit=1, either=((name, "x"),)),
        PgQuery(limit=1, order=name),
    ]
    for query in queries:
        with pytest.raises(ValueError, match="not allowlisted"):
            builder.query(partition, query)
        with pytest.raises(ValueError, match="not allowlisted"):
            builder.query_across_partitions(cloud="c", customer_id="a", query=query)
    if name != "doc":  # a plain identifier; it is refused above because it is not listed
        with pytest.raises(ValueError, match="plain identifiers"):
            StatementBuilder(builder.table, {name})


@pytest.mark.parametrize("value", HOSTILE, ids=ascii)
def test_hostile_values_are_bound(value: str) -> None:
    builder = _builder(table_for(container_spec("policy")))

    def build(v: str) -> Statement:
        query = PgQuery(
            limit=3,
            eq=(("status", v),),
            any_of=(("kind", (v,)),),
            either=(("status", v), ("kind", v)),
            order="kind",
            after=v,
        )
        return builder.query({"customer_id": "a"}, query)

    assert build(value).sql == build("plain").sql
    assert build(value).args == ("a", value, [value], value, value, value, 3)


def test_catalog_fields_are_accepted() -> None:
    assert StatementBuilder(table_for(container_spec("catalog")), FIELDS).fields == FIELDS


@pytest.mark.parametrize(("cloud", "customer"), [("", "a"), ("c", ""), (None, "a"), ("c", None)])
async def test_cross_partition_query_needs_cloud_and_customer(cloud: Any, customer: Any) -> None:
    rows = _collection("catalog", allow_cross_partition=True)
    with pytest.raises(InvalidSchemaError) as caught:
        await rows.query_across_partitions(
            cloud=cloud, customer_id=customer, query=PgQuery(limit=1)
        )
    assert caught.value.reason == "postgres_partition_required"


async def test_cross_partition_query_is_opt_in() -> None:
    with pytest.raises(ValueError, match="does not allow"):
        await _collection("catalog").query_across_partitions(
            cloud="c", customer_id="a", query=PgQuery(limit=1)
        )


def test_audit_is_not_served() -> None:
    with pytest.raises(ValueError, match="append-only"):
        _collection("audit")


def test_query_bounds() -> None:
    for limit in (0, -1, MAX_QUERY_LIMIT + 1):
        with pytest.raises(ValueError, match="limit"):
            PgQuery(limit=limit)
    with pytest.raises(ValueError, match="after requires order"):
        PgQuery(limit=1, after="x")


def test_ttl_rules() -> None:
    partition, document = {"customer_id": "a"}, {"id": "x", "customer_id": "a"}
    plain = StatementBuilder(table_for(container_spec("policy")))
    assert plain.insert(partition, document).args[-1] is None
    with pytest.raises(ValueError, match="no TTL"):
        plain.insert(partition, document, ttl_seconds=5)
    for default, expected in ((-1, None), (90, 90.0)):
        spec = ContainerSpec("short", ("/customer_id",), "tests", default_ttl=default)
        builder = StatementBuilder(table_for(spec))
        assert builder.upsert(partition, document).args[-1] == expected
        assert builder.upsert(partition, document, ttl_seconds=5).args[-1] == 5.0
        for bad in (0, -1, True):
            with pytest.raises(ValueError, match="at least 1"):
                builder.upsert(partition, document, ttl_seconds=bad)


def test_system_fields_are_not_stored() -> None:
    builder = StatementBuilder(table_for(container_spec("policy")))
    document = {"id": "x", "customer_id": "a", "_etag": "e", "_ts": 1, "n": {"_kept": 1}}
    stored = builder.upsert({"customer_id": "a"}, document).args[2]
    assert stored == {"id": "x", "customer_id": "a", "n": {"_kept": 1}}
    assert "_etag" in document
