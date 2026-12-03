"""Offline validator for the PRP-109 hosted north-star evidence directory. Stdlib only, no network.

    python scripts/gates/north_star_evidence.py validate docs/evidence/north-star/<date>-<tag>
    python scripts/gates/north_star_evidence.py validate --require-complete <directory>

Layout (``docs/evidence/north-star/<yyyy-mm-dd>-<image-tag>/``)::

    readiness.json   {"result": PASS|FAIL|OPEN, "reason"?, "checks": [{"component", "status", ...}]}
                     (the ``north-star-readiness`` job output; PASS needs key-wrap, capture,
                     policy-evaluation and notification all ``ok``)
    trail.json       the ``GET /api/v1/governance/trail`` response (ten steps, ``complete``,
                     ``chain_verified``, ``truncated``)
    steps.json       {"image_tag", "complete", "chain_verified", "steps": [{"step", "status":
                     present|missing|failed|open, "at", "ids", "reason"}]} written by the spec
    deliveries.json  {"webhook_configured": bool, "deliveries": [{"delivery_id", "status", ...}]}
    playwright.md    the operator's run note (command, result line, date)
    README.md

Rules: the directory name is ``<yyyy-mm-dd>-<image tag>``; ``steps.json`` lists the ten steps in
scenario order; a step marked ``present`` carries an ``at`` timestamp and at least one id; an
``open`` or ``failed`` step carries a reason (a run that was not performed is OPEN, never passed);
``complete`` equals "every step present" in both ``steps.json`` and ``trail.json`` and the two
agree, as does ``chain_verified``; a step present in ``steps.json`` must be present in the trail;
``notified`` present needs a delivered delivery; readiness must be PASS before any step may be
``present``; every file is scanned and refused if it holds a credential-shaped string, a URL, a
host name, an Azure resource id, or a raw identifier (SSN, e-mail address, card number). Evidence
holds ids, timestamps and pseudonyms only. Session or token files in the directory are refused.

Exit 0 = valid, 1 = invalid (every problem listed), 2 = refused (not a directory).
With ``--require-complete`` a valid directory that still has an open, failed or missing step
exits 1: the scenario has not passed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Final

EXIT_OK: Final = 0
EXIT_INVALID: Final = 1
EXIT_REFUSED: Final = 2

REQUIRED_FILES: Final = (
    "readiness.json",
    "trail.json",
    "steps.json",
    "deliveries.json",
    "playwright.md",
    "README.md",
)
FORBIDDEN_NAMES: Final = re.compile(
    r"(^|[-_.])(auth|storage[-_]?state|session[-_]?storage|cookies?|token|har)([-_.]|$)",
    re.IGNORECASE,
)
STEP_ORDER: Final = (
    "registered",
    "approved",
    "captured",
    "classified",
    "violation_opened",
    "notified",
    "fix_proposed",
    "fix_approved",
    "fix_verified",
    "violation_resolved",
)
STEP_STATUSES: Final = frozenset({"present", "missing", "failed", "open"})
TRAIL_STATUSES: Final = frozenset({"present", "missing", "failed"})
READINESS_COMPONENTS: Final = ("key-wrap", "capture", "policy-evaluation", "notification")
DIR_NAME_RE: Final = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)$")

_HOST = re.compile(
    r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|us|gov|azure\.[a-z]+)(?![a-z0-9-]|\.[a-z0-9])",
    re.IGNORECASE,
)
# (label, pattern); the label is reported, never the matched text.
_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("a URL", re.compile(r"\b[a-z][a-z0-9+.-]{1,12}://", re.IGNORECASE)),
    ("a host name", _HOST),
    ("a JWT-like token", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}")),
    ("a bearer credential", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)),
    ("a private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "a provider credential prefix",
        re.compile(
            r"\b(?:AKIA[0-9A-Z]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|xox[a-z]-)"
        ),
    ),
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
    ("a US SSN", re.compile(r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])")),
    ("an e-mail address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b")),
    ("a card number", re.compile(r"(?<![\d-])(?:\d{4}[ -]?){3}\d{4}(?![\d-])")),
)
_LONG_RUN = re.compile(r"[A-Za-z0-9+/_-]{40,}={0,2}")
_HEX_ONLY = re.compile(r"^(?:sha256[:-])?[0-9a-fA-F]+$")


def scan_text(text: str) -> list[str]:
    """Return the labels of every forbidden shape found in ``text``."""
    found = [label for label, pattern in _PATTERNS if pattern.search(text)]
    for match in _LONG_RUN.finditer(text):
        value = match.group(0)
        if (
            not _HEX_ONLY.match(value)
            and re.search(r"[a-z]", value)
            and re.search(r"[A-Z0-9]", value)
        ):
            found.append("a key-shaped value")
            break
    return found


def _json_strings(node: Any) -> list[str]:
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


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _instant(value: Any) -> bool:
    if not _nonempty_str(value):
        return False
    try:
        datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _load_json(path: Path, problems: list[str]) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        problems.append(f"{path.name}: not valid JSON")
        return None


def _check_readiness(doc: Any, problems: list[str]) -> str | None:
    if not isinstance(doc, Mapping):
        problems.append("readiness.json: must be a JSON object")
        return None
    result = doc.get("result")
    if result not in {"PASS", "FAIL", "OPEN"}:
        problems.append("readiness.json: result must be PASS, FAIL or OPEN")
        return None
    if result == "OPEN" and not _nonempty_str(doc.get("reason")):
        problems.append("readiness.json: an OPEN result needs a reason")
    checks = doc.get("checks")
    if not isinstance(checks, list):
        problems.append("readiness.json: checks must be a list")
        return str(result)
    status = {
        str(c.get("component")): c.get("status")
        for c in checks
        if isinstance(c, Mapping) and _nonempty_str(c.get("component"))
    }
    if result == "PASS":
        for component in READINESS_COMPONENTS:
            if status.get(component) != "ok":
                problems.append(f"readiness.json: PASS needs component {component!r} to be ok")
        if any(value != "ok" for value in status.values()):
            problems.append("readiness.json: PASS but a component is not ok")
    return str(result)


def _check_trail(doc: Any, problems: list[str]) -> tuple[list[Mapping[str, Any]], bool | None]:
    """Return the trail's steps (validated) and its ``complete`` flag."""
    if not isinstance(doc, Mapping):
        problems.append("trail.json: must be a JSON object")
        return [], None
    steps = doc.get("steps")
    if not isinstance(steps, list) or len(steps) != len(STEP_ORDER):
        problems.append("trail.json: steps must list exactly the ten steps")
        return [], None
    rows: list[Mapping[str, Any]] = []
    for index, (row, expected) in enumerate(zip(steps, STEP_ORDER, strict=True)):
        if not isinstance(row, Mapping) or row.get("step") != expected:
            problems.append(f"trail.json: step {index + 1} must be {expected!r}")
            return [], None
        if row.get("status") not in TRAIL_STATUSES:
            problems.append(
                f"trail.json: step {expected!r} status must be present, missing or failed"
            )
        rows.append(row)
    complete, verified = doc.get("complete"), doc.get("chain_verified")
    if not isinstance(complete, bool) or not isinstance(verified, bool):
        problems.append("trail.json: complete and chain_verified must be booleans")
        return rows, None
    if complete != all(r.get("status") == "present" for r in rows):
        problems.append("trail.json: complete does not match the step statuses")
    if complete and not verified:
        problems.append("trail.json: a complete trail must have chain_verified true")
    return rows, complete


def _check_steps(
    doc: Any,
    trail_rows: list[Mapping[str, Any]],
    trail_doc: Any,
    readiness: str | None,
    deliveries: Any,
    problems: list[str],
) -> bool:
    """Validate steps.json; return True when every step is present."""
    if not isinstance(doc, Mapping):
        problems.append("steps.json: must be a JSON object")
        return False
    steps = doc.get("steps")
    if not isinstance(steps, list) or len(steps) != len(STEP_ORDER):
        problems.append("steps.json: steps must list exactly the ten steps")
        return False
    all_present = True
    any_present = False
    for index, (row, expected) in enumerate(zip(steps, STEP_ORDER, strict=True)):
        if not isinstance(row, Mapping) or row.get("step") != expected:
            problems.append(f"steps.json: step {index + 1} must be {expected!r}")
            return False
        status = row.get("status")
        if status not in STEP_STATUSES:
            problems.append(
                f"steps.json: step {expected!r} status must be present, missing, failed or open"
            )
            all_present = False
            continue
        if status != "present":
            all_present = False
        if status == "present":
            any_present = True
            if not _instant(row.get("at")):
                problems.append(f"steps.json: step {expected!r} is present without an at timestamp")
            ids = row.get("ids")
            if not (isinstance(ids, list) and ids and all(_nonempty_str(i) for i in ids)):
                problems.append(f"steps.json: step {expected!r} is present without evidence ids")
            if trail_rows and trail_rows[index].get("status") != "present":
                problems.append(f"steps.json: step {expected!r} is present but the trail disagrees")
        elif status in {"open", "failed"} and not _nonempty_str(row.get("reason")):
            problems.append(f"steps.json: step {expected!r} is {status} without a reason")
    complete, verified = doc.get("complete"), doc.get("chain_verified")
    if not isinstance(complete, bool) or not isinstance(verified, bool):
        problems.append("steps.json: complete and chain_verified must be booleans")
    else:
        if complete != all_present:
            problems.append("steps.json: complete does not match the step statuses")
        if isinstance(trail_doc, Mapping):
            if trail_doc.get("complete") is not complete:
                problems.append("steps.json: complete differs from trail.json")
            if trail_doc.get("chain_verified") is not verified:
                problems.append("steps.json: chain_verified differs from trail.json")
        if complete and not verified:
            problems.append("steps.json: a complete run must have chain_verified true")
    if any_present and readiness != "PASS":
        problems.append("readiness.json: steps are present but readiness is not PASS")
    notified = steps[STEP_ORDER.index("notified")]
    if isinstance(notified, Mapping) and notified.get("status") == "present":
        rows = deliveries.get("deliveries") if isinstance(deliveries, Mapping) else None
        if not (
            isinstance(rows, list)
            and any(isinstance(r, Mapping) and r.get("status") == "delivered" for r in rows)
        ):
            problems.append("deliveries.json: notified is present but no delivery is delivered")
    return all_present


def _check_deliveries(doc: Any, problems: list[str]) -> None:
    if not isinstance(doc, Mapping):
        problems.append("deliveries.json: must be a JSON object")
        return
    if not isinstance(doc.get("webhook_configured"), bool):
        problems.append("deliveries.json: webhook_configured must be a boolean")
    rows = doc.get("deliveries")
    if not isinstance(rows, list):
        problems.append("deliveries.json: deliveries must be a list")
        return
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping) or not _nonempty_str(row.get("status")):
            problems.append(f"deliveries.json: delivery {index} needs a status")


def validate(directory: Path) -> tuple[list[str], bool]:
    """Return (problems, all ten steps present). An empty problem list means valid."""
    problems: list[str] = []
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    for path in files:
        if FORBIDDEN_NAMES.search(path.stem) or path.suffix.lower() == ".har":
            problems.append(
                f"{path.relative_to(directory).as_posix()}: session and token files are forbidden"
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
            problems.append(f"{rel}: contains {label} (ids, timestamps and pseudonyms only)")
    for name in ("playwright.md", "README.md"):
        path = directory / name
        if path.is_file() and not path.read_text(encoding="utf-8", errors="replace").strip():
            problems.append(f"{name}: empty")
    if not DIR_NAME_RE.match(directory.name):
        problems.append("directory name must be <yyyy-mm-dd>-<image-tag>")

    def load(name: str) -> Any:
        path = directory / name
        return _load_json(path, problems) if path.is_file() else None

    readiness = _check_readiness(load("readiness.json"), problems)
    trail_doc = load("trail.json")
    trail_rows, _ = _check_trail(trail_doc, problems) if trail_doc is not None else ([], None)
    deliveries = load("deliveries.json")
    if deliveries is not None:
        _check_deliveries(deliveries, problems)
    steps_doc = load("steps.json")
    all_present = False
    if steps_doc is not None:
        all_present = _check_steps(
            steps_doc, trail_rows, trail_doc, readiness, deliveries, problems
        )
        tag = steps_doc.get("image_tag") if isinstance(steps_doc, Mapping) else None
        match = DIR_NAME_RE.match(directory.name)
        if _nonempty_str(tag) and match and match.group(2) != tag:
            problems.append("steps.json: image_tag does not equal the directory's image tag")
    return problems, all_present


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate a north-star evidence directory.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("validate", help="validate one evidence directory offline")
    check.add_argument("directory", type=Path)
    check.add_argument(
        "--require-complete",
        action="store_true",
        help="also fail while any step is open, failed or missing (the scenario has not passed)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    directory: Path = args.directory
    if not directory.is_dir():
        print("refused: not a directory", file=sys.stderr)
        return EXIT_REFUSED
    problems, all_present = validate(directory)
    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        print(f"invalid: {len(problems)} problem(s)")
        return EXIT_INVALID
    if args.require_complete and not all_present:
        print("incomplete: at least one step is not present (OPEN is not passed)")
        return EXIT_INVALID
    print(
        "valid" if all_present else "valid (not every step is present: recorded OPEN, not passed)"
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
