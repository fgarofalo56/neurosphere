"""The package has no write call: reads only, and the one POST is the search query."""

from __future__ import annotations

import re
from pathlib import Path

from neurosphere_connector_purview import DESCRIPTOR, PurviewConnector

from .purview_fakes import Recorder, account, context

PACKAGE = Path(__file__).resolve().parents[2] / "neurosphere_connector_purview"


def _source() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(PACKAGE.glob("*.py")))


def test_no_write_verbs_in_the_package() -> None:
    text = _source()
    assert not re.search(r"\.(put|patch|delete|request|stream)\(", text)
    assert len(re.findall(r"\.post\(", text)) == 1  # the Discovery query, a read-only search
    assert not re.search(r"entity/bulk|/relationship|typedefs|classification/", text)


async def test_runtime_calls_are_get_and_the_search_post_only() -> None:
    recorder = Recorder(account())
    ctx, _ = context(recorder)
    await PurviewConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert recorder.methods <= {"GET", "POST"}
    posts = [r for r in recorder.requests if r.method == "POST"]
    assert posts and all(r.url.path.endswith("/datamap/api/search/query") for r in posts)


def test_descriptor_is_read_only_and_names_the_retirement() -> None:
    assert DESCRIPTOR.mode == "read"
    assert DESCRIPTOR.status == "built"
    assert "2027-11-12" in DESCRIPTOR.display_name
    assert "retiring" in DESCRIPTOR.display_name
