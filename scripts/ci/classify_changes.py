"""Classify a pull request's changed paths as docs-only or not, for ci.yml.

Reads one repository-relative path per line on stdin (``git diff --name-only`` of the PR merge
commit against its first parent) and prints ``docs_only=true`` or ``docs_only=false``, the
format GitHub Actions reads from ``$GITHUB_OUTPUT``.

The rule is conservative on purpose. A path list counts as docs-only only when the event is a
pull request, the list is non-empty, and every path is documentation:
under ``docs/``, ``PRPs/`` or ``changelog.d/``, or a ``.md`` file anywhere. Anything else
(workflows, ``mkdocs.yml``, code, lockfiles, an empty diff) runs the full suite. Push and manual
runs always run the full suite.

Usage: git diff --name-only HEAD^1 HEAD | python scripts/ci/classify_changes.py --event pull_request
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable

DOC_PREFIXES = ("docs/", "PRPs/", "changelog.d/")


def is_doc_path(path: str) -> bool:
    """True when a changed path is documentation that no build or runtime consumes as code."""
    return path.startswith(DOC_PREFIXES) or path.endswith(".md")


def docs_only(event: str, paths: Iterable[str]) -> bool:
    """True only for a pull request whose non-empty change set is all documentation."""
    if event != "pull_request":
        return False
    changed = [p.strip() for p in paths if p.strip()]
    return bool(changed) and all(is_doc_path(p) for p in changed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Classify a PR's changed paths as docs-only.")
    parser.add_argument("--event", required=True, help="github.event_name")
    args = parser.parse_args(argv)
    paths = sys.stdin.read().splitlines()
    result = docs_only(args.event, paths)
    print(f"changed paths: {len([p for p in paths if p.strip()])}", file=sys.stderr)
    print(f"docs_only={'true' if result else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
