"""The CI python test shards must cover exactly the pytest `testpaths`.

The python suite is split across matrix jobs by top-level test root. A root that
is in `testpaths` but in no shard would silently stop running in CI, so this
test pins the two lists together and checks the gate job that keeps the
required check name.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
GATE_NAME = "python (ruff, pyright, pytest, pip-audit)"


def _jobs() -> dict:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    return workflow["jobs"]


def _invocations() -> list[tuple[list[str], list[str]]]:
    """One (paths, ignored paths) pair per pytest invocation across all shards."""
    shards = _jobs()["python-tests"]["strategy"]["matrix"]["shard"]
    result: list[tuple[list[str], list[str]]] = []
    for shard in shards:
        for line in shard["invocations"].splitlines():
            tokens = line.split()
            if not tokens:
                continue
            ignores = [t.removeprefix("--ignore=") for t in tokens if t.startswith("--ignore=")]
            paths = [t for t in tokens if not t.startswith("-")]
            assert len(paths) + len(ignores) == len(tokens), f"unexpected flag in {line!r}"
            result.append((paths, ignores))
    return result


def test_shards_cover_testpaths_exactly_once() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    testpaths = pyproject["tool"]["pytest"]["ini_options"]["testpaths"]
    # `services` is run per member (api, workers, docs-assistant); services/api is split further.
    expected: list[str] = []
    for root in testpaths:
        if root == "services":
            expected += sorted(
                f"services/{p.name}" for p in (ROOT / "services").iterdir() if p.is_dir()
            )
        else:
            expected.append(root)

    # Every path a shard names, and the directories its --ignore flags carve out of it.
    named = [path for paths, _ in _invocations() for path in paths]
    ignored = [path for _, ignores in _invocations() for path in ignores]
    # services/api and the top-level `tests` root are each split in two: one shard names
    # sub-directories, the other runs the rest of the root by --ignore of exactly those.
    sub_paths = [p for p in named if p.startswith(("services/api/tests/", "tests/"))]
    whole = [p for p in named if p not in sub_paths]

    # The explicitly named sub-directories must equal what the other shards ignore,
    # so each test runs in exactly one shard.
    assert sorted(sub_paths) == sorted(ignored)
    assert len(sub_paths) == len(set(sub_paths))
    for path in sub_paths:
        # A sub-directory, or a test file (tests/security/authz is split by file).
        assert (ROOT / path).is_dir() or (ROOT / path).is_file(), path
    assert sorted(whole) == sorted(expected)
    assert len(whole) == len(set(whole))


def test_shards_run_the_default_marker_selection() -> None:
    steps = _jobs()["python-tests"]["steps"]
    pytest_steps = [step for step in steps if step.get("name") == "Pytest"]
    assert len(pytest_steps) == 1
    script = pytest_steps[0]["run"]
    assert "uv run pytest -q -n auto --dist loadfile $args || rc=1" in script
    assert script.rstrip().endswith("exit $rc")
    assert "-m " not in script


def test_gate_keeps_the_required_name_and_needs_every_python_job() -> None:
    jobs = _jobs()
    gate = jobs["python"]
    assert gate["name"] == GATE_NAME
    assert sorted(gate["needs"]) == [
        "changes",
        "python-docs-guard",
        "python-static",
        "python-tests",
    ]
    assert gate["if"] == "always()"
    script = gate["steps"][0]["run"]
    assert 'test "$CHANGES" = "success"' in script
    assert 'test "$STATIC" = "success"' in script
    assert 'test "$TESTS" = "success"' in script
    # Docs-only PRs: the shards must be skipped and the docs guard must pass instead.
    assert 'test "$GUARD" = "success"' in script
    assert 'test "$DOCS_ONLY" = "false"' in script
    assert jobs["python-tests"]["strategy"]["fail-fast"] is False


FRONTEND_GATE = "frontend (lint, typecheck, vitest, audit)"
DOCS_SKIPPABLE = (
    "python-tests",
    "python-static",
    "frontend-checks",
    "frontend-e2e",
    "helm",
    "egress-compose",
)
# Required checks (or cheap ones they rely on) that must never hinge on the changes job: if it
# failed, a dependant would be skipped, and a skipped required check counts as passing.
ALWAYS_RUN = ("planning", "mermaid", "bicep")


def test_frontend_gate_keeps_the_required_name_and_docs_only_rule() -> None:
    gate = _jobs()["frontend"]
    assert gate["name"] == FRONTEND_GATE
    assert sorted(gate["needs"]) == ["changes", "frontend-checks", "frontend-e2e"]
    assert gate["if"] == "always()"
    script = gate["steps"][0]["run"]
    assert 'test "$CHANGES" = "success"' in script
    assert 'test "$CHECKS" = "success"' in script
    assert 'test "$E2E" = "success"' in script
    assert 'test "$DOCS_ONLY" = "false"' in script


def test_docs_only_skip_wiring() -> None:
    jobs = _jobs()
    for name in DOCS_SKIPPABLE:
        assert jobs[name]["needs"] == "changes", name
        assert jobs[name]["if"] == "needs.changes.outputs.docs_only != 'true'", name
    select = jobs["python-docs-guard-select"]
    assert select["needs"] == "changes"
    assert select["if"] == "needs.changes.outputs.docs_only == 'true'"
    guard = jobs["python-docs-guard"]
    assert guard["needs"] == ["changes", "python-docs-guard-select"]
    assert guard["if"] == "needs.changes.outputs.docs_only == 'true'"
    # One job per chunk; a failing chunk must not cancel the others.
    assert guard["strategy"]["fail-fast"] is False
    assert "fromJSON(needs.python-docs-guard-select.outputs.matrix)" in str(
        guard["strategy"]["matrix"]["chunk"]
    )
    for name in ALWAYS_RUN:
        assert "needs" not in jobs[name], name
        assert "if" not in jobs[name], name


def test_ci_has_no_workflow_level_path_filter() -> None:
    # A path-filtered workflow leaves its required checks pending forever on a filtered PR.
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    triggers = workflow.get("on", workflow.get(True))  # PyYAML reads a bare `on` key as True
    for event in ("pull_request", "push"):
        spec = triggers[event] or {}
        assert "paths" not in spec, event
        assert "paths-ignore" not in spec, event


def test_e2e_runs_four_shards() -> None:
    e2e = _jobs()["frontend-e2e"]
    assert e2e["strategy"]["matrix"]["shard"] == [1, 2, 3, 4]
    run = next(s["run"] for s in e2e["steps"] if s.get("name", "").startswith("E2E"))
    assert run.endswith("--shard=${{ matrix.shard }}/4")
