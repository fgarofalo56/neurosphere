"""PRP-88 item 1: the worker composition and container bindings, per role, against goldens.

Captured on the unmodified tree before Cosmos / Event Hubs / Blob construction moves out of
``runtime/factories.py``; later items must leave both goldens unchanged. Regenerate (only for an
intended change) with ``NS_UPDATE_GOLDENS=1``.
"""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any

from neurosphere_workers.runtime.factories import BUILDERS

from .conftest import (
    CONFIGURED_ENV,
    REGEN_ENV,
    REGENERATE,
    UNBUILDABLE,
    Recorder,
    variant_key,
)

GOLDEN_DIR = Path(__file__).parent / "golden"
COMPOSITION_GOLDEN = GOLDEN_DIR / "worker_composition.json"
BINDINGS_GOLDEN = GOLDEN_DIR / "worker_container_bindings.json"
EXPECTED_ROLES = (
    "actions",
    "aggregates",
    "alerting",
    "attestation",
    "azure_monitor_ai",
    "billing_export",
    "budget_eval",
    "connector_runner",
    "detections",
    "evaluation",
    "foundry_discovery",
    "gateway_poll",
    "hitl_timers",
    "ingestion",
    "lifecycle",
    "notifications",
    "policy_eval",
    "projections",
    "recommendations",
)
#: Roles also recorded on their configured path, as ``<role>[configured]`` (the idle or default
#: path is the plain ``<role>`` entry).
CONFIGURED_ROLES = (
    "actions",
    "azure_monitor_ai",
    "billing_export",
    "detections",
    "evaluation",
    "foundry_discovery",
    "gateway_poll",
    "lifecycle",
)
EXPECTED_KEYS = tuple(
    sorted((*EXPECTED_ROLES, *(variant_key(role, True) for role in CONFIGURED_ROLES)))
)


def _render(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


async def _record_all(record_role: Recorder) -> tuple[str, str]:
    composition: dict[str, Any] = {}
    bindings: dict[str, Any] = {}
    for role in sorted(BUILDERS):
        for configured in (False, True):
            if configured and role not in CONFIGURED_ENV:
                continue
            recorded = await record_role(role, configured)
            key = variant_key(role, configured)
            composition[key] = recorded["composition"]
            bindings[key] = recorded["bindings"]
    return _render(composition), _render(bindings)


def _check(golden: Path, actual: str, regenerate: bool) -> None:
    if regenerate:
        golden.parent.mkdir(exist_ok=True)
        golden.write_text(actual, encoding="utf-8", newline="\n")
        return
    assert golden.exists(), f"no golden; run with {REGEN_ENV}=1 to create it"
    expected = golden.read_text(encoding="utf-8")
    difference = "\n".join(
        difflib.unified_diff(
            expected.splitlines(), actual.splitlines(), "golden", "composed", lineterm=""
        )
    )
    assert expected == actual, f"{golden.name} changed:\n{difference[:6000]}"


async def test_worker_composition_matches_goldens(record_role: Recorder) -> None:
    regenerate = REGENERATE
    composition, bindings = await _record_all(record_role)
    _check(COMPOSITION_GOLDEN, composition, regenerate)
    _check(BINDINGS_GOLDEN, bindings, regenerate)


async def test_recording_is_deterministic(record_role: Recorder) -> None:
    first = await _record_all(record_role)
    second = await _record_all(record_role)
    assert first == second


def test_goldens_cover_every_role_and_see_stores() -> None:
    composition = json.loads(COMPOSITION_GOLDEN.read_text(encoding="utf-8"))
    bindings = json.loads(BINDINGS_GOLDEN.read_text(encoding="utf-8"))
    assert tuple(sorted(BUILDERS)) == EXPECTED_ROLES
    assert tuple(sorted(CONFIGURED_ENV)) == CONFIGURED_ROLES
    assert tuple(sorted(composition)) == EXPECTED_KEYS
    assert tuple(sorted(bindings)) == EXPECTED_KEYS
    # a recording that saw nothing would pass trivially
    built = [name for name, doc in composition.items() if doc["class"] != UNBUILDABLE]
    assert built, "no role could be built"
    assert any(bindings[name].get("bound") for name in built)
    assert any(
        "neurosphere_core:CosmosAggregateStore" in composition[name].get("reaches", [])
        for name in built
    )
