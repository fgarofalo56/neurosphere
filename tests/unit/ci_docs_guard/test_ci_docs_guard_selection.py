"""ci.yml docs-only guard selection (scripts/ci/docs_guard_tests.py).

On a docs-only PR the python shards are skipped and only this selection runs, so it must keep
finding the tests that read documentation, and its invocations must keep the shard separation
(same-named test directories shadow each other inside one pytest session).
"""

from __future__ import annotations

import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NS = runpy.run_path(str(ROOT / "scripts" / "ci" / "docs_guard_tests.py"))
select = NS["select"]
references_docs = NS["references_docs"]
GROUPS = NS["GROUPS"]

# Known documentation readers; each must stay covered by the selection.
KNOWN_READERS = (
    "tests/docs/test_runbook_commands.py",
    "tests/docs/test_reference_coverage.py",
    "tests/release/test_changelog.py",
    "tests/test_render_mermaid.py",
    "tests/unit/planning_index_check/test_prp_index_check.py",
    "services/api/tests/admin_system_api/test_checklist.py",
    "services/api/tests/audit_api/test_search.py",
    "services/workers/tests/detections_worker/test_end_to_end.py",
    "services/docs-assistant/tests/test_corpus_boundary.py",
    "packages/core/tests/compliance_lib/test_claims.py",
)


def _covered(path: str, selected: list[str]) -> bool:
    return any(path == s or path.startswith(s + "/") for s in selected)


def test_known_documentation_readers_are_selected() -> None:
    selected = [p for group in select() for p in group]
    missing = [p for p in KNOWN_READERS if not _covered(p, selected)]
    assert not missing, missing


def test_every_selected_path_exists_and_stays_in_its_group() -> None:
    groups = select()
    assert len(groups) == len(GROUPS)
    for paths, roots in zip(groups, GROUPS, strict=True):
        assert paths == sorted(set(paths))
        for path in paths:
            assert (ROOT / path).exists(), path
            assert any(path == r or path.startswith(r + "/") for r in roots), (path, roots)


def test_no_whole_suite_root_is_selected() -> None:
    # One hit directly in a suite root must select the file, not the whole suite.
    selected = [p for group in select() for p in group]
    for root in ("tests", "services/api/tests", "packages/core/tests", "services/workers/tests"):
        assert root not in selected


def test_string_literals_match_but_comments_and_docstrings_do_not() -> None:
    assert references_docs('ROOT = Path(".") / "docs" / "runbooks"\n')
    assert references_docs('RUNBOOK = "docs/runbooks/system-settings.md"\n')
    assert references_docs('d = root / "PRPs" / "backlog"\n')
    assert references_docs('text = read("CHANGELOG.md")\n')
    assert not references_docs('"""See docs/runbooks/ingest.md."""\nx = 1  # docs/a.md\n')
    assert not references_docs('def f():\n    """Uses docs/x.md."""\n    return "/docs"\n')
    # HTTP routes and URLs are not repository paths.
    assert not references_docs('ROUTES = {"/docs", "/docs/oauth2-redirect"}\n')
    assert not references_docs('SPEC = "https://opentelemetry.io/docs/specs/otlp/"\n')
    # A file that does not parse is selected, so a syntax error cannot hide a test.
    assert references_docs("def broken(:\n")


matrix = NS["matrix"]
chunk = NS["chunk"]
MAX_TESTS_PER_JOB = NS["MAX_TESTS_PER_JOB"]


def test_matrix_runs_exactly_the_selection_and_keeps_chunks_inside_a_group() -> None:
    entries = matrix()
    names = [e["name"] for e in entries]
    assert len(names) == len(set(names)), names
    chunked = sorted(p for e in entries for p in e["args"].split())
    assert chunked == sorted(p for group in select() for p in group)
    for entry in entries:
        paths = entry["args"].split()
        groups = {
            i
            for p in paths
            for i, roots in enumerate(GROUPS)
            if any(p == r or p.startswith(r + "/") for r in roots)
        }
        # Same-named test dirs shadow each other in one pytest session: never mix groups.
        assert len(groups) == 1, entry


def test_chunk_balances_and_isolates_a_heavy_path() -> None:
    weights = {"a": 900, "b": 300, "c": 300, "d": 200, "e": 100}
    parts = chunk(list(weights), weights, 700)
    assert ["a"] in parts
    assert sorted(p for part in parts for p in part) == sorted(weights)
    assert len(parts) == 3
    assert chunk(["x"], {"x": 5}, MAX_TESTS_PER_JOB) == [["x"]]
