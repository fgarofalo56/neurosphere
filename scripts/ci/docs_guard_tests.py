"""Select the python tests a docs-only pull request can break, for ci.yml `python-docs-guard`.

A docs-only PR (see classify_changes.py) skips the four python test shards. Many tests still
read documentation: runbooks, the API reference, ADRs, PRPs, the changelog, evidence files and
marketing claims. This script finds them so a docs edit cannot break them unseen.

Selection, by static parsing (no imports, no collection):

* Scan every ``.py`` file under a test directory (a path component named ``tests``) of each
  pytest root, plus ``test_*.py`` / ``conftest.py`` anywhere under a root.
* A file matches when one of its string literals (not comments, not docstrings) names a doc
  path: exactly ``docs``, ``PRPs`` or ``changelog.d``, or containing ``docs/``, ``PRPs/``,
  ``changelog.d/``, ``.md``, ``README`` or ``CHANGELOG``. That covers both
  ``ROOT / "docs" / "runbooks"`` and ``"docs/runbooks/x.md"``. URL-shaped literals (leading
  ``/`` or containing ``://``) are routes or links, not repo paths. A file that does not parse
  matches, so a syntax error cannot hide a test. Over-selection only costs time.
* A match selects its whole directory, so helpers and ``conftest.py`` pull in their sibling
  tests. A match directly in a suite root (``tests/`` or ``<member>/tests``) selects only that
  file when it is a test file, so one hit cannot pull in a whole suite.

Output: one pytest invocation per line, grouped exactly like the CI shards. Same-named test
directories shadow each other inside one pytest session, so ``tests``, ``services/api``, the
other services, and ``packages connectors`` stay separate invocations.

Usage: python scripts/ci/docs_guard_tests.py
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# One tuple per pytest invocation; mirrors the shard separation in ci.yml.
GROUPS: tuple[tuple[str, ...], ...] = (
    ("tests",),
    ("services/api",),
    ("services/workers", "services/docs-assistant"),
    ("packages", "connectors"),
)

EXACT = frozenset({"docs", "PRPs", "changelog.d"})
PATTERN = re.compile(r"docs/|PRPs/|changelog\.d/|\.md\b|README|CHANGELOG")
SKIP_DIRS = frozenset({"__pycache__", "node_modules", ".venv", ".pytest_cache", "build", "dist"})


def _docstring_ids(tree: ast.AST) -> set[int]:
    """ids of string constants that are bare expression statements (docstrings and the like)."""
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }


def names_doc_path(value: str) -> bool:
    """True when one string literal names a repository documentation path.

    URL-shaped strings (an HTTP route such as ``/docs/oauth2-redirect``, or anything with
    ``://``) are not repository paths; matching them pulled the whole 3-minute authz suite in.
    """
    if value.startswith("/") or "://" in value:
        return False
    return value in EXACT or PATTERN.search(value) is not None


def references_docs(source: str) -> bool:
    """True when a string literal in ``source`` names a documentation path."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return True
    skip = _docstring_ids(tree)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skip
            and names_doc_path(node.value)
        ):
            return True
    return False


def _is_candidate(rel: Path) -> bool:
    if rel.suffix != ".py" or any(part in SKIP_DIRS for part in rel.parts):
        return False
    return "tests" in rel.parts[:-1] or rel.name.startswith("test_") or rel.name == "conftest.py"


def _is_suite_root(directory: Path, group_roots: tuple[str, ...]) -> bool:
    """A pytest root itself, or the top `tests` directory of a workspace member."""
    if directory.as_posix() in group_roots:
        return True
    return directory.name == "tests" and "tests" not in directory.parts[:-1]


def select(root: Path = ROOT) -> list[list[str]]:
    """Selected paths per group (repository-relative, POSIX), empty groups dropped."""
    result: list[list[str]] = []
    for group_roots in GROUPS:
        picked: set[str] = set()
        for top in group_roots:
            base = root / top
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*.py")):
                rel = path.relative_to(root)
                if not _is_candidate(rel):
                    continue
                if not references_docs(path.read_text(encoding="utf-8", errors="replace")):
                    continue
                if not _is_suite_root(rel.parent, group_roots):
                    picked.add(rel.parent.as_posix())
                elif rel.name.startswith("test_"):
                    picked.add(rel.as_posix())
        # Drop any path already covered by a selected ancestor directory.
        kept = sorted(p for p in picked if not any(p.startswith(q + "/") for q in picked if q != p))
        if kept:
            result.append(kept)
    return result


def main() -> int:
    groups = select()
    if not groups:
        print("no docs-reading tests found; the selection rule is broken", file=sys.stderr)
        return 1
    for paths in groups:
        print(" ".join(paths))
    total = sum(len(paths) for paths in groups)
    print(f"selected {total} paths in {len(groups)} invocations", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
