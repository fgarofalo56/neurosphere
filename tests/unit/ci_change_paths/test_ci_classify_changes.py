"""ci.yml docs-only classification (scripts/ci/classify_changes.py).

A wrong "docs-only" answer skips the test shards for a code change, so every non-doc shape
must classify as code, and an empty or non-PR change set must too.
"""

from __future__ import annotations

import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "classify_changes.py"
NS = runpy.run_path(str(SCRIPT))
docs_only = NS["docs_only"]


@pytest.mark.parametrize(
    "paths",
    [
        ["docs/runbooks/ingest.md"],
        ["PRPs/backlog/PRP-140-x.md", "PRPs/INDEX.md"],
        ["changelog.d/issue-410.md"],
        ["README.md", "SECURITY.md", "services/api/README.md"],
        ["docs/evidence/G07/map/server-timings.json"],
    ],
)
def test_documentation_only_change_sets(paths: list[str]) -> None:
    assert docs_only("pull_request", paths) is True


@pytest.mark.parametrize(
    "paths",
    [
        ["docs/index.md", "mkdocs.yml"],
        ["docs/index.md", ".github/workflows/ci.yml"],
        ["frontend/src/app.tsx"],
        ["services/api/neurosphere_api/admin/system/checklist.py"],
        ["uv.lock"],
        ["pyproject.toml"],
        ["docs.md.py"],
        ["scripts/validate_planning.py", "PRPs/INDEX.md"],
        ["DOCS/x.md.bak"],
    ],
)
def test_any_code_path_runs_the_full_suite(paths: list[str]) -> None:
    assert docs_only("pull_request", paths) is False


def test_empty_change_set_is_not_docs_only() -> None:
    assert docs_only("pull_request", []) is False
    assert docs_only("pull_request", ["", "  "]) is False


@pytest.mark.parametrize("event", ["push", "workflow_dispatch", "schedule", "pull_request_target"])
def test_non_pull_request_events_always_run_everything(event: str) -> None:
    assert docs_only(event, ["docs/index.md"]) is False


def test_cli_prints_github_output_line() -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--event", "pull_request"],
        input="docs/a.md\nPRPs/b.md\n",
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "docs_only=true"
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--event", "pull_request"],
        input="docs/a.md\nfrontend/x.ts\n",
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "docs_only=false"
