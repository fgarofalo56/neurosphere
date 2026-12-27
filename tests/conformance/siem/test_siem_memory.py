"""PRP-92 item 4: the shared SIEM checks over an in-memory sink, and twins that must fail them."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.audit.siem import SiemSink

_CHECKS = Path(__file__).resolve().with_name("checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_siem_checks_memory"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


class MemorySiemSink:
    """The reference network sink: a destination that is up (a list) or down (``None``)."""

    name = "memory"

    def __init__(self, bodies: list[bytes] | None) -> None:
        self._bodies = bodies

    async def emit(self, event: Mapping[str, Any]) -> None:
        if self._bodies is None:
            raise ConnectionError("destination down")
        body = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        self._bodies.append(body.encode())


class SwallowingSink:
    """Broken twin: hides every delivery failure from the caller."""

    name = "swallowing"

    def __init__(self, inner: SiemSink) -> None:
        self._inner = inner

    async def emit(self, event: Mapping[str, Any]) -> None:
        with contextlib.suppress(Exception):
            await self._inner.emit(event)


class MemoryHarness:
    def __init__(self) -> None:
        self.bodies: list[bytes] = []

    def new_sink(self) -> SiemSink:
        return MemorySiemSink(self.bodies)

    def new_unreachable_sink(self) -> SiemSink:
        return MemorySiemSink(None)

    async def received(self, count: int) -> list[bytes]:
        assert len(self.bodies) >= count, f"expected {count} records, got {len(self.bodies)}"
        return list(self.bodies)


class SwallowingHarness(MemoryHarness):
    def new_unreachable_sink(self) -> SiemSink:
        return SwallowingSink(super().new_unreachable_sink())


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_memory_sink_passes(name: str) -> None:
    await checks.CHECKS[name](MemoryHarness())


@pytest.mark.parametrize(
    ("name", "violation"),
    [
        ("unreachable_destination_raises", "must raise"),
        ("exporter_isolates_a_failing_sink", "the failing sink was not counted"),
    ],
)
async def test_swallowing_twin_fails(name: str, violation: str) -> None:
    with pytest.raises(AssertionError, match=violation):
        await checks.CHECKS[name](SwallowingHarness())


def test_checks_table_is_complete() -> None:
    assert set(checks.CHECKS) == {
        "one_record_per_event",
        "body_is_stable_sorted_ascii_json",
        "redacted_fields_stay_redacted",
        "unreachable_destination_raises",
        "exporter_isolates_a_failing_sink",
    }
