"""PRP-117 item 5: conformance by discovery.

Every package that registers a descriptor under the ``neurosphere.connectors`` entry point group is
enrolled here with no edit to this directory. Each is built with ``conformance_factory()`` (fakes
only) under a socket guard that refuses any non-loopback connect, then run through the contract kit:
the read profile for a read connector or a ``not_built`` scaffold (a scaffold claims no write
support), the write profile for a built write connector.

Nothing below depends on which packages are ``built``: a connector PRP flips its own descriptor and
this suite follows.
"""

from __future__ import annotations

import ipaddress
import socket
import sys
from collections.abc import Iterator
from dataclasses import replace
from importlib import invalidate_caches
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import Any

import pytest
from neurosphere_connector import ConnectorDescriptor, NotBuiltConnector
from neurosphere_connector.contract_kit import (
    check_connector_contract,
    check_write_connector_contract,
)

GROUP = "neurosphere.connectors"


def discover_entry_points() -> list[EntryPoint]:
    """Every installed descriptor entry point, sorted by name."""
    return sorted(entry_points(group=GROUP), key=lambda ep: ep.name)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse any non-loopback connect (loopback stays open for the event loop self-pipe)."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _check(address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if not (isinstance(host, str) and ipaddress.ip_address(host).is_loopback):
            raise AssertionError(f"contract-kit conformance must not open a socket: {host!r}")

    def connect(self: socket.socket, address: Any) -> None:
        _check(address)
        real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        _check(address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)


def descriptor_problems(entry_name: str, descriptor: ConnectorDescriptor) -> list[str]:
    """Static consistency problems between an entry point, its descriptor and its manifest."""
    problems: list[str] = []
    if entry_name != descriptor.kind:
        problems.append(f"entry name {entry_name!r} differs from kind {descriptor.kind!r}")
    connector = descriptor.conformance_factory()
    manifest = connector.manifest
    if set(manifest.supported_clouds) != set(descriptor.supported_clouds) or len(
        manifest.supported_clouds
    ) != len(descriptor.supported_clouds):
        problems.append(
            f"manifest clouds {sorted(manifest.supported_clouds)} differ from "
            f"descriptor clouds {sorted(descriptor.supported_clouds)}"
        )
    # A built connector reads its vendor through the egress-guarded client, so an empty host list
    # reaches nothing. The only exemption: a manifest that claims no capability beyond health
    # reporting has nothing to reach.
    capabilities = {str(getattr(c, "value", c)) for c in manifest.capabilities}
    if (
        descriptor.status == "built"
        and capabilities - {"health_reporting"}
        and not descriptor.allowed_hosts
    ):
        problems.append("built connector declares capabilities but no allowed_hosts")
    return problems


async def kit_violations(descriptor: ConnectorDescriptor) -> list[tuple[str, str]]:
    """Run the profile that fits the descriptor on its fake-built connector."""
    connector = descriptor.conformance_factory()
    if descriptor.mode == "write" and descriptor.status == "built":
        found = await check_write_connector_contract(connector)
    else:
        found = await check_connector_contract(connector)
    return [(v.code, v.message) for v in found]


_ENTRY_POINTS = discover_entry_points()


def test_at_least_one_connector_is_discovered() -> None:
    # Guards against the parametrization below going empty (and so passing vacuously).
    assert _ENTRY_POINTS


@pytest.mark.parametrize("entry_point", _ENTRY_POINTS, ids=lambda ep: ep.name)
async def test_discovered_connector_conforms(entry_point: EntryPoint) -> None:
    descriptor = entry_point.load()
    assert isinstance(descriptor, ConnectorDescriptor)
    assert descriptor_problems(entry_point.name, descriptor) == []
    assert await kit_violations(descriptor) == []


def _scaffold(kind: str = "broken_demo") -> ConnectorDescriptor:
    from neurosphere_connector import not_built_descriptor

    return not_built_descriptor(
        kind=kind, display_name="Broken demo", package_dir="broken-demo", owner_prp="PRP-0"
    )


async def test_a_broken_discovered_connector_fails_the_kit() -> None:
    good = _scaffold()
    assert await kit_violations(good) == []

    class NoHealth(NotBuiltConnector):
        health = None  # type: ignore[assignment]

    broken = replace(
        good, conformance_factory=lambda: NoHealth(good.conformance_factory().manifest)
    )
    codes = {code for code, _ in await kit_violations(broken)}
    assert "health_missing" in codes


def test_descriptor_problems_catch_mismatches() -> None:
    good = _scaffold()
    assert descriptor_problems("broken_demo", good) == []
    assert descriptor_problems("other_name", good)
    assert descriptor_problems("broken_demo", replace(good, supported_clouds=("government",)))


def test_a_built_connector_with_capabilities_needs_a_host() -> None:
    scaffold = _scaffold()
    manifest = scaffold.conformance_factory().manifest
    capable = manifest.model_copy(update={"capabilities": ["usage_reports"]})
    built = replace(
        scaffold,
        status="built",
        not_built_reason=None,
        conformance_factory=lambda: NotBuiltConnector(capable),
    )
    assert any("allowed_hosts" in p for p in descriptor_problems("broken_demo", built))
    with_host = replace(built, allowed_hosts=("api.example.com",))
    assert descriptor_problems("broken_demo", with_host) == []


@pytest.fixture
def tmp_registered_package(tmp_path: Path) -> Iterator[str]:
    """A package registered only through a ``.dist-info/entry_points.txt`` on ``sys.path``."""
    module = "tmp_estate_pkg_for_conformance"
    (tmp_path / f"{module}.py").write_text(
        "from neurosphere_connector import not_built_descriptor\n"
        "DESCRIPTOR = not_built_descriptor(\n"
        '    kind="tmp_enrolled", display_name="Tmp enrolled",\n'
        '    package_dir="tmp-enrolled", owner_prp="PRP-0",\n'
        ")\n",
        encoding="utf-8",
    )
    dist = tmp_path / "tmp_estate_pkg_for_conformance-0.0.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: tmp-estate-pkg-for-conformance\nVersion: 0.0.0\n",
        encoding="utf-8",
    )
    (dist / "entry_points.txt").write_text(
        f"[{GROUP}]\ntmp_enrolled = {module}:DESCRIPTOR\n", encoding="utf-8"
    )
    sys.path.insert(0, str(tmp_path))
    invalidate_caches()
    try:
        yield module
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop(module, None)
        invalidate_caches()


async def test_a_package_registered_from_a_tmp_path_is_enrolled_without_a_test_edit(
    tmp_registered_package: str,
) -> None:
    enrolled = [ep for ep in discover_entry_points() if ep.name == "tmp_enrolled"]
    assert len(enrolled) == 1
    descriptor = enrolled[0].load()
    assert descriptor_problems(enrolled[0].name, descriptor) == []
    assert await kit_violations(descriptor) == []
