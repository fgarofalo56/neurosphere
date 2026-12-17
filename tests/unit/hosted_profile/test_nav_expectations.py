"""PRP-82 item 3: every manifest route has a hosted navigation-walk expectation.

The signed-in walk (``frontend/tests/hosted/hosted-nav-walk.spec.ts``) is operator-attended and
never runs in CI, so this offline test is what stops a new route escaping it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "frontend" / "src" / "app" / "route-manifest.json"
EXPECTATIONS = ROOT / "frontend" / "tests" / "hosted" / "nav-expectations.json"
SOURCE_KEYS = {"foundry", "apim_gateway", "billing", "azure_monitor_telemetry"}
OWNER = re.compile(r"^PRP-\d+$")


def _manifest_routes() -> list[str]:
    return list(json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"])


def _expectations() -> dict[str, dict[str, Any]]:
    return dict(json.loads(EXPECTATIONS.read_text(encoding="utf-8"))["routes"])


def _missing_allowed_fields(entry: dict[str, Any]) -> list[str]:
    """Names of the allowed/answers fields that lack a reason or an owning PRP."""
    problems: list[str] = []
    allowed = entry.get("allowed")
    if allowed is not None:
        if not str(allowed.get("reason", "")).strip():
            problems.append("allowed.reason")
        if not OWNER.match(str(allowed.get("owner", ""))):
            problems.append("allowed.owner")
    for index, answer in enumerate(entry.get("answers", [])):
        if not str(answer.get("reason", "")).strip():
            problems.append(f"answers[{index}].reason")
        if not OWNER.match(str(answer.get("owner", ""))):
            problems.append(f"answers[{index}].owner")
        # Issue 560: no page on the hosted site may cause a 5xx, so none can be allowed here.
        if not isinstance(answer.get("status"), int) or not 400 <= answer["status"] < 500:
            problems.append(f"answers[{index}].status")
        if not str(answer.get("path_prefix", "")).startswith("/api/"):
            problems.append(f"answers[{index}].path_prefix")
    return problems


def test_every_manifest_route_has_an_expectation() -> None:
    missing = sorted(set(_manifest_routes()) - set(_expectations()))
    assert missing == [], f"routes without a hosted nav-walk expectation: {missing}"


def test_no_expectation_for_a_route_that_is_gone() -> None:
    stale = sorted(set(_expectations()) - set(_manifest_routes()))
    assert stale == [], f"expectations for routes not in the manifest: {stale}"


def test_every_entry_has_rows_or_an_allowed_reason() -> None:
    bare = sorted(
        route
        for route, entry in _expectations().items()
        if not entry.get("rows") and not entry.get("allowed")
    )
    assert bare == [], f"entries with neither a rows test id nor an allowed object: {bare}"


def test_allowed_entries_carry_a_reason_and_an_owning_prp() -> None:
    bad = {
        route: problems
        for route, entry in _expectations().items()
        if (problems := _missing_allowed_fields(entry))
    }
    assert bad == {}, f"allowed entries lacking a reason or an owner: {bad}"


def test_sources_are_known_source_keys() -> None:
    unknown = {
        route: sorted(set(entry["sources"]) - SOURCE_KEYS)
        for route, entry in _expectations().items()
        if set(entry.get("sources", [])) - SOURCE_KEYS
    }
    assert unknown == {}, f"unknown source keys: {unknown}"


def test_detail_routes_name_a_list_route_in_the_manifest() -> None:
    routes = set(_manifest_routes())
    bad = sorted(
        route
        for route, entry in _expectations().items()
        if "via" in entry and entry["via"].get("list") not in routes
    )
    assert bad == [], f"via.list is not a manifest route: {bad}"


def _rows_without_a_way_to_pass(entry: dict[str, Any]) -> bool:
    """True when a rows entry could never record a reason for showing no row and no marker.

    The walk fails a page with a rows test id, zero rows and no empty marker unless the entry
    carries ``allowed.no_rows_reason`` (honoured only while no source is connected or failing).
    An entry with ``rows`` and ``allowed`` that has neither that reason nor any source is
    a page that can only ever pass by rendering rows or an empty marker, which is the intent;
    but it must say so explicitly instead of leaving the fallback implicit.
    """
    if not entry.get("rows") or not entry.get("allowed"):
        return False
    has_reason = bool(str(entry["allowed"].get("no_rows_reason", "")).strip())
    return not has_reason and not entry.get("sources")


def test_rows_entries_state_a_no_rows_reason_or_name_their_sources() -> None:
    bad = sorted(
        route for route, entry in _expectations().items() if _rows_without_a_way_to_pass(entry)
    )
    assert bad == [], f"rows entries with neither allowed.no_rows_reason nor sources: {bad}"


def test_no_rows_reason_is_never_set_without_rows_and_is_not_blank() -> None:
    bad = sorted(
        route
        for route, entry in _expectations().items()
        if "no_rows_reason" in entry.get("allowed", {})
        and (not entry.get("rows") or not str(entry["allowed"]["no_rows_reason"]).strip())
    )
    assert bad == [], f"no_rows_reason without rows, or blank: {bad}"


@pytest.mark.parametrize(
    ("entry", "flagged"),
    [
        ({"rows": "x", "allowed": {"reason": "r", "owner": "PRP-1"}}, True),
        ({"rows": "x", "allowed": {"reason": "r", "owner": "PRP-1", "no_rows_reason": " "}}, True),
        (
            {"rows": "x", "allowed": {"reason": "r", "owner": "PRP-1", "no_rows_reason": "why"}},
            False,
        ),
        (
            {"rows": "x", "sources": ["foundry"], "allowed": {"reason": "r", "owner": "PRP-1"}},
            False,
        ),
        ({"allowed": {"reason": "r", "owner": "PRP-1"}}, False),
    ],
)
def test_the_checker_flags_a_rows_entry_with_neither_reason_nor_sources(
    entry: dict[str, Any], flagged: bool
) -> None:
    assert _rows_without_a_way_to_pass(entry) is flagged


@pytest.mark.parametrize(
    "entry",
    [
        {"rows": "x", "allowed": {"reason": "", "owner": "PRP-1"}},
        {"allowed": {"reason": "why", "owner": ""}},
        {"allowed": {"reason": "why", "owner": "somebody"}},
        {"rows": "x", "answers": [{"status": 404, "path_prefix": "/api/v1/x", "reason": "r"}]},
        {
            "rows": "x",
            "answers": [
                {"status": 503, "path_prefix": "/api/v1/x", "reason": "r", "owner": "PRP-1"}
            ],
        },
    ],
)
def test_the_checker_rejects_an_allowed_entry_without_reason_or_owner(
    entry: dict[str, Any],
) -> None:
    assert _missing_allowed_fields(entry)
