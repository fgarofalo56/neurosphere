"""Every statement is a fixed SELECT with a column allowlist; inputs are bound parameters only.

The read path has no write call: the only POST is the Statement Execution request and only GET
follows result chunks. The push module is not imported by the read path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from neurosphere_connector_unity_catalog import DESCRIPTOR, UnityCatalogConnector, queries
from neurosphere_connector_unity_catalog.client import Budget, run_statement

from .unity_fakes import Recorder, context, workspace

PACKAGE = Path(__file__).resolve().parents[2] / "neurosphere_connector_unity_catalog"
READ_MODULES = ("__init__.py", "client.py", "connector.py", "hosts.py", "queries.py", "readers.py")
_WRITE_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|CREATE|ALTER|DROP|GRANT|REVOKE|SET|TRUNCATE)\b", re.I
)
ALLOWED = {
    queries.GOVERNED_TAGS: queries.GOVERNED_TAGS_COLUMNS,
    queries.TABLE_TAGS: queries.TABLE_TAGS_COLUMNS,
    queries.COLUMN_TAGS: queries.COLUMN_TAGS_COLUMNS,
    queries.TABLE_LINEAGE: queries.TABLE_LINEAGE_COLUMNS,
}


@pytest.mark.parametrize("statement", queries.ALL_STATEMENTS)
def test_statements_are_selects_with_their_column_allowlist(statement: str) -> None:
    assert statement.startswith("SELECT ")
    assert not _WRITE_SQL.search(statement)
    assert ";" not in statement and "--" not in statement and "{" not in statement
    select = statement.split(" FROM ", 1)[0].removeprefix("SELECT ").removeprefix("DISTINCT ")
    assert tuple(c.strip() for c in select.split(",")) == ALLOWED[statement]
    assert "*" not in select


def test_read_modules_have_no_write_call_and_no_push_import() -> None:
    text = "\n".join((PACKAGE / m).read_text(encoding="utf-8") for m in READ_MODULES)
    assert not re.search(r"\.(put|patch|delete|request|stream)\(", text)
    assert len(re.findall(r"\.post\(", text)) == 1  # the statement request
    assert "lineage_push" not in text.replace("lineage_push.py", "")
    assert "external-lineage" not in text and "lineage-tracking" not in text


async def test_runtime_sends_only_fixed_statements_with_bound_parameters() -> None:
    recorder = Recorder(workspace())
    ctx, _ = context(recorder)
    await UnityCatalogConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert {r.method for r in recorder.requests} <= {"POST", "GET"}
    for request in recorder.requests:
        assert request.url.path == "/api/2.0/sql/statements"
        body = json.loads(request.content)
        assert body["statement"] in queries.ALL_STATEMENTS
        assert body["format"] == "JSON_ARRAY" and body["disposition"] == "INLINE"
        assert body["row_limit"] == 5000
        names = {p["name"] for p in body["parameters"]}
        assert names <= {"catalog", "prefix"}


async def test_run_statement_refuses_a_statement_not_in_the_constants() -> None:
    recorder = Recorder(workspace())
    ctx, _ = context(recorder)
    with pytest.raises(ValueError):
        await run_statement(
            ctx.http,
            "adb-1.1.azuredatabricks.net",
            "w1",
            "SELECT * FROM main.sales.orders",
            {},
            1,
            await ctx.tokens.get("x"),
            Budget(1),
        )
    assert recorder.requests == []
