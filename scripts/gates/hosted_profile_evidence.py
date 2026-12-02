"""Offline validator for the PRP-82 hosted-profile evidence directory. Stdlib only, no network.

    python scripts/gates/hosted_profile_evidence.py validate docs/evidence/hosted/<date>-<tag>

Layout (``docs/evidence/hosted/<yyyy-mm-dd>-<image-tag>/``)::

    plan.json      {"plan_hash": ..., "image_tag": ..., "date": "yyyy-mm-dd"}
    sources.json   {"sources": {name: {"result": PASS|OPEN|FAIL, "reason": ..., "counts": {...}}}}
                   (copied from the PRP-139 ``hosted_real_tenant.py verify`` output)
    nav-walk.json  [{"route", "status": "pass"|"fail", "rows_seen", "allowed_reason"}, ...]
    copilot.json   {"copilot": "answered", "answer_length": n, "citation_count": n}
                   or {"copilot": "open", "reason": "..."}
    build.json     {"served_build": "<identifier the frontend serves>"}
    README.md

Rules: the directory name equals ``<plan date>-<image tag>``; the served build equals the deployed
image tag (a stale site fails); a ``seed.json`` anywhere is a failure (D20: no hosted seed); every
file is scanned and rejected if it holds a GUID, a URL host, a token, a key-shaped value or an
Azure resource id. Evidence holds counts and names only.

Exit 0 = valid, 1 = invalid (every problem listed), 2 = refused (not a directory).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_REFUSED = 2

REQUIRED_FILES = (
    "plan.json",
    "sources.json",
    "nav-walk.json",
    "copilot.json",
    "build.json",
    "README.md",
)
FORBIDDEN_FILES = ("seed.json",)
DIR_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)$")
SOURCE_RESULTS = frozenset({"PASS", "OPEN", "FAIL"})

_AZURE_HOST = re.compile(
    r"\b(?:[a-z0-9-]+\.)+(?:azure\.(?:com|net|us)|azurewebsites\.(?:net|us)"
    r"|windows\.(?:net|us)|microsoftonline\.(?:com|us)|azure-api\.net|azurecr\.io"
    r"|azurefd\.net|azureedge\.net)(?![a-z0-9-])",
    re.IGNORECASE,
)
# Any dotted host ending in a common TLD; a trailing ".json"-style extension is not a host.
_GENERIC_HOST = re.compile(
    r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|us|gov)(?![a-z0-9-]|\.[a-z0-9])",
    re.IGNORECASE,
)

# (label, pattern) pairs; the label is reported, never the matched text.
_REDACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "a GUID",
        re.compile(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
        ),
    ),
    ("a URL host", re.compile(r"\bhttps?://", re.IGNORECASE)),
    ("an Azure host name", _AZURE_HOST),
    ("a host name", _GENERIC_HOST),
    ("a JWT-like token", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}")),
    ("a bearer credential", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)),
    (
        "an Azure resource id",
        re.compile(r"/(?:subscriptions|resourcegroups|providers)/", re.IGNORECASE),
    ),
    (
        "a key-shaped assignment",
        re.compile(
            r"""(?:key|secret|password|passwd|pwd|token|sig|sas)["']?\s*[:=]\s*["']?[A-Za-z0-9+/=_-]{16,}""",
            re.IGNORECASE,
        ),
    ),
)
_LONG_BASE64 = re.compile(r"[A-Za-z0-9+/_-]{40,}={0,2}")
_HEX_ONLY = re.compile(r"^(?:sha256[:-])?[0-9a-fA-F]+$")


def scan_text(text: str) -> list[str]:
    """Return the labels of every forbidden shape found in ``text``."""
    found = [label for label, pattern in _REDACTION_PATTERNS if pattern.search(text)]
    for match in _LONG_BASE64.finditer(text):
        value = match.group(0)
        # A plan hash is hex; a long mixed-case/digit run is key-shaped.
        if (
            not _HEX_ONLY.match(value)
            and re.search(r"[a-z]", value)
            and re.search(r"[A-Z0-9]", value)
        ):
            found.append("a key-shaped value")
            break
    return found


def _json_strings(node: Any) -> list[str]:
    """Every decoded string value and key in a parsed JSON document."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, Mapping):
        out: list[str] = []
        for key, value in node.items():
            out.append(str(key))
            out.extend(_json_strings(value))
        return out
    if isinstance(node, list):
        return [text for item in node for text in _json_strings(item)]
    return []


def _scan_file(path: Path, text: str) -> list[str]:
    """Scan raw text, plus every decoded string for JSON (defeats unicode-escape bypass)."""
    found = scan_text(text)
    if path.suffix.lower() == ".json":
        try:
            doc = json.loads(text)
        except ValueError:
            return found
        for decoded in _json_strings(doc):
            found.extend(label for label in scan_text(decoded) if label not in found)
    return found


def _load_json(path: Path, problems: list[str]) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        problems.append(f"{path.name}: not valid JSON")
        return None


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_plan(doc: Any, dirname: str, problems: list[str]) -> str | None:
    if not isinstance(doc, Mapping):
        problems.append("plan.json: must be a JSON object")
        return None
    tag, date, plan_hash = doc.get("image_tag"), doc.get("date"), doc.get("plan_hash")
    if not _nonempty_str(plan_hash):
        problems.append("plan.json: plan_hash is required")
    if not _nonempty_str(tag):
        problems.append("plan.json: image_tag is required")
        return None
    if not _nonempty_str(date):
        problems.append("plan.json: date is required")
        return str(tag)
    if dirname != f"{date}-{tag}":
        problems.append("directory name must be <plan.json date>-<plan.json image_tag>")
    return str(tag)


def _check_sources(doc: Any, problems: list[str]) -> None:
    sources = doc.get("sources") if isinstance(doc, Mapping) else None
    if not isinstance(sources, Mapping) or not sources:
        problems.append(
            "sources.json: a non-empty 'sources' object of per-source status is required"
        )
        return
    for name, entry in sources.items():
        if not isinstance(entry, Mapping) or entry.get("result") not in SOURCE_RESULTS:
            problems.append(f"sources.json: source {name!r} needs a result of PASS, OPEN or FAIL")
            continue
        counts = entry.get("counts", {})
        if not isinstance(counts, Mapping) or not all(_is_count(v) for v in counts.values()):
            problems.append(f"sources.json: source {name!r} counts must be non-negative integers")


def _check_nav_walk(doc: Any, problems: list[str]) -> None:
    declared: Any = None
    routes: Any = doc
    if isinstance(doc, Mapping):
        routes, declared = doc.get("routes"), doc.get("route_count")
    if not isinstance(routes, list) or not routes:
        problems.append("nav-walk.json: a non-empty list of routes is required")
        return
    passed, seen = 0, set()
    for index, item in enumerate(routes):
        if not isinstance(item, Mapping) or not _nonempty_str(item.get("route")):
            problems.append(f"nav-walk.json: entry {index} needs a route")
            continue
        route = str(item["route"])
        if route in seen:
            problems.append(f"nav-walk.json: route {route!r} appears twice")
        seen.add(route)
        if item.get("status") == "pass":
            passed += 1
        else:
            problems.append(f"nav-walk.json: route {route!r} did not pass")
        rows = item.get("rows_seen")
        if not _is_count(rows):
            problems.append(f"nav-walk.json: route {route!r} rows_seen must be a count")
        elif rows == 0 and not _nonempty_str(item.get("allowed_reason")):
            problems.append(f"nav-walk.json: route {route!r} is empty without an allowed_reason")
    total = declared if declared is not None else len(routes)
    if passed != total:
        problems.append(f"nav-walk.json: pass count {passed} does not equal route count {total}")


def _check_copilot(doc: Any, problems: list[str]) -> None:
    if not isinstance(doc, Mapping):
        problems.append("copilot.json: must be a JSON object")
    elif doc.get("copilot") == "answered":
        if not (_is_count(doc.get("answer_length")) and doc["answer_length"] > 0):
            problems.append("copilot.json: answered needs answer_length > 0")
        if not _is_count(doc.get("citation_count")):
            problems.append("copilot.json: answered needs citation_count")
    elif doc.get("copilot") == "open":
        if not _nonempty_str(doc.get("reason")):
            problems.append("copilot.json: 'copilot: open' needs a reason")
    else:
        problems.append("copilot.json: copilot must be 'answered' or 'open'")


def _check_build(doc: Any, tag: str | None, problems: list[str]) -> None:
    served = doc.get("served_build") if isinstance(doc, Mapping) else None
    if not _nonempty_str(served):
        problems.append("build.json: served_build is required")
    elif tag is not None and served != tag:
        problems.append(
            "build.json: served build does not equal the deployed image tag (stale site)"
        )


def validate(directory: Path) -> list[str]:
    """Return every problem found in the evidence directory (empty list = valid)."""
    problems: list[str] = []
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    for path in files:
        if path.name in FORBIDDEN_FILES:
            problems.append(
                f"{path.relative_to(directory).as_posix()}: a hosted seed is forbidden (D20)"
            )
    for name in REQUIRED_FILES:
        if not (directory / name).is_file():
            problems.append(f"{name}: missing")
    for path in files:
        rel = path.relative_to(directory).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            problems.append(f"{rel}: not readable as UTF-8 text")
            continue
        for label in _scan_file(path, text):
            problems.append(f"{rel}: contains {label} (counts and names only)")

    def load(name: str) -> Any:
        path = directory / name
        return _load_json(path, problems) if path.is_file() else None

    if not DIR_NAME_RE.match(directory.name):
        problems.append("directory name must be <yyyy-mm-dd>-<image-tag>")
    plan = load("plan.json")
    tag = _check_plan(plan, directory.name, problems) if plan is not None else None
    for name, check in (
        ("sources.json", _check_sources),
        ("nav-walk.json", _check_nav_walk),
        ("copilot.json", _check_copilot),
    ):
        doc = load(name)
        if doc is not None:
            check(doc, problems)
    build = load("build.json")
    if build is not None:
        _check_build(build, tag, problems)
    return problems


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate a hosted-profile evidence directory.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("validate", help="validate one evidence directory offline")
    check.add_argument("directory", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    directory: Path = args.directory
    if not directory.is_dir():
        print("refused: not a directory", file=sys.stderr)
        return EXIT_REFUSED
    problems = validate(directory)
    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        print(f"invalid: {len(problems)} problem(s)")
        return EXIT_INVALID
    print("valid")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
