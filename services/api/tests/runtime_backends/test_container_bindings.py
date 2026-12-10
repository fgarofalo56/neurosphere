"""PRP-87 item 4: which Cosmos container each store is bound to (guard for the builder rewiring).

The composition snapshot records classes, factory counts and routes but not container names, so
a store silently bound to the wrong container would pass it. This test composes the ``commercial``
and ``government`` snapshot profiles the same way (the snapshot's recorder and profiles are
imported, not copied) and records:

* ``requested``: the sorted multiset of container names asked of the fake Cosmos databases (the
  async one and the synchronous price-store one, which is tagged ``sync:``);
* ``bound``: ``"<class identity> -> <container>"`` for every object reachable from ``app.state``
  or a shared key that directly holds one of those containers.

The golden was captured from the pre-rewiring code and must stay identical through item 4.
Regenerate (only for an intended change) with ``NS_SNAPSHOT_REGEN=1``.
"""

from __future__ import annotations

import difflib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from composition_snapshot import recorder  # pyright: ignore[reportMissingImports]
from composition_snapshot.profiles import PROFILES  # pyright: ignore[reportMissingImports]
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, default_builders
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    FakeContainer,
    FakeDatabase,
)

GOLDEN = Path(__file__).parent / "goldens" / "container_bindings.json"
REGEN_ENV = "NS_SNAPSHOT_REGEN"
_PROFILES = [profile for profile in PROFILES if profile.name in ("commercial", "government")]
_MAX_DEPTH = 6


@contextmanager
def _record_requests() -> Iterator[list[str]]:
    requested: list[str] = []
    original = FakeDatabase.get_container_client
    sync_original = recorder._FakeSyncDatabase.get_container_client  # pyright: ignore[reportPrivateUsage]

    def async_spy(self: FakeDatabase, name: str) -> FakeContainer:
        requested.append(name)
        return original(self, name)

    def sync_spy(self: Any, name: str) -> Any:
        requested.append(f"sync:{name}")
        return sync_original(self, name)

    FakeDatabase.get_container_client = async_spy  # type: ignore[method-assign]
    recorder._FakeSyncDatabase.get_container_client = sync_spy  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    try:
        yield requested
    finally:
        FakeDatabase.get_container_client = original  # type: ignore[method-assign]
        recorder._FakeSyncDatabase.get_container_client = sync_original  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]


def _bindings(roots: list[object]) -> list[str]:
    """``"<identity> -> <container>"`` for each reachable holder of a fake container."""
    found: set[str] = set()
    visited: set[int] = {id(root) for root in roots}
    level = list(roots)
    for _ in range(_MAX_DEPTH + 1):
        following: list[object] = []
        for node in level:
            if isinstance(node, type) or recorder._boundary(node):  # pyright: ignore[reportPrivateUsage]
                continue
            for child in recorder._children(node):  # pyright: ignore[reportPrivateUsage]
                if isinstance(child, FakeContainer):
                    found.add(f"{recorder.class_identity(node)} -> {child.name}")
                elif id(child) not in visited:
                    visited.add(id(child))
                    following.append(child)
        level = following
    return sorted(found)


def _compose(profile: recorder.Profile, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    roots: list[object] = []

    def capture(ctx: BuildContext) -> None:
        roots.extend(dict(getattr(ctx.app.state, "_state")).values())  # noqa: B009
        roots.extend(getattr(ctx, "_state").shared.values())  # noqa: B009

    builders = (*default_builders(), BuilderSpec("container-capture", (), capture))
    with _record_requests() as requested:
        recorder.record_profile(profile, monkeypatch, builders=builders)
    return {"requested": sorted(requested), "bound": _bindings(roots)}


def _render(documents: dict[str, Any]) -> str:
    return json.dumps(documents, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def test_container_bindings_match_golden(monkeypatch: pytest.MonkeyPatch) -> None:
    regenerate = os.environ.get(REGEN_ENV) == "1"  # read before the recorder clears NS_*
    documents = {profile.name: _compose(profile, monkeypatch) for profile in _PROFILES}
    actual = _render(documents)
    if regenerate:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(actual, encoding="utf-8", newline="\n")
        return
    assert GOLDEN.exists(), f"no golden; run with {REGEN_ENV}=1 to create it"
    expected = GOLDEN.read_text(encoding="utf-8")
    difference = "\n".join(
        difflib.unified_diff(
            expected.splitlines(), actual.splitlines(), "golden", "composed", lineterm=""
        )
    )
    assert expected == actual, f"container bindings changed:\n{difference[:6000]}"


def test_the_guard_sees_containers() -> None:
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for name in ("commercial", "government"):
        assert len(golden[name]["requested"]) > 10
        assert golden[name]["bound"]
