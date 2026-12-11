"""PRP-85 item 4: port inventory covers every port, resolves, and the generated page is current."""

from __future__ import annotations

import importlib
from pathlib import Path

import neurosphere_core.platform.ports as ports_module
import pytest
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.inventory import (
    PAGE_PATH,
    PORTS,
    REGENERATE_COMMAND,
    PortSpec,
    port,
    render_markdown,
)
from neurosphere_core.platform.registry import PortName

ROOT = Path(__file__).resolve().parents[4]
NON_PROTOCOL_EXPORTS = {"AccessToken", "TelemetryExporters"}
PRP_88_PROTOCOLS = {
    PortName.event_consumer: "neurosphere_core.eventstream.EventConsumer",
    PortName.object_store: "neurosphere_core.objectstore.ObjectStore",
}


def _resolve(dotted: str) -> object:
    module_path, _, attr = dotted.rpartition(".")
    return getattr(importlib.import_module(module_path), attr)


def _live() -> list[PortSpec]:
    return [spec for spec in PORTS if spec.introduced_by is None]


def test_one_spec_per_port_name() -> None:
    names = [spec.name for spec in PORTS]
    assert len(names) == len(set(names)), "duplicate PortSpec"
    assert set(names) == set(PortName)
    assert len(PORTS) == len(PortName)


def test_port_lookup() -> None:
    assert port(PortName.audit_store).name is PortName.audit_store
    assert port("search").name is PortName.search
    with pytest.raises(ValueError, match="unknown port"):
        port("not_a_port")


@pytest.mark.parametrize("spec", _live(), ids=lambda s: s.name.value)
def test_protocol_resolves(spec: PortSpec) -> None:
    assert _resolve(spec.protocol) is not None


@pytest.mark.parametrize("spec", PORTS, ids=lambda s: s.name.value)
def test_azure_implementations_resolve(spec: PortSpec) -> None:
    for dotted in spec.implementations.get(DeploymentTarget.AZURE, ()):
        resolved = _resolve(dotted)
        assert callable(resolved), dotted


def test_prp_88_ports_are_introduced() -> None:
    # PRP-88 cleared the two introduced_by flags PRP-85 left; no entry may be pending now.
    pending = [spec.name for spec in PORTS if spec.introduced_by is not None]
    assert pending == []
    for name, protocol in PRP_88_PROTOCOLS.items():
        spec = port(name)
        assert spec.protocol == protocol
        assert isinstance(_resolve(protocol), type)


def test_every_port_protocol_is_inventoried() -> None:
    by_protocol = {spec.protocol: spec for spec in PORTS}
    for name in ports_module.__all__:
        if name in NON_PROTOCOL_EXPORTS:
            continue
        expected = getattr(ports_module, name)
        matches = [spec for spec in _live() if _resolve(spec.protocol) is expected]
        assert matches, f"Protocol {name} in platform.ports.__all__ has no PortSpec; add one"
    assert len(by_protocol) == len(PORTS)


def test_missing_implementations_carry_a_reason() -> None:
    for spec in PORTS:
        for target in DeploymentTarget:
            if not spec.implementations.get(target):
                reason = spec.disabled_reason.get(target, "")
                assert reason, f"{spec.name.value} has no {target.value} implementation or reason"
        for target in (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES):
            assert "PRP-" in spec.disabled_reason[target], spec.name.value


def test_required_ports_have_an_azure_implementation() -> None:
    for spec in PORTS:
        if spec.required:
            assert spec.implementations[DeploymentTarget.AZURE], spec.name.value
        elif not spec.implementations.get(DeploymentTarget.AZURE):
            assert spec.disabled_reason[DeploymentTarget.AZURE], spec.name.value


def test_inventory_module_loads_no_implementation_modules() -> None:
    source = (
        Path(importlib.import_module("neurosphere_core.platform.inventory").__file__ or "")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    imports = [line for line in source if line.startswith(("import ", "from "))]
    assert not any("azure" in line or "cosmos" in line for line in imports)


def test_generated_page_is_current() -> None:
    page = ROOT / PAGE_PATH
    assert page.is_file(), f"{PAGE_PATH} missing; run: {REGENERATE_COMMAND}"
    current = page.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert current == render_markdown(), f"{PAGE_PATH} is stale; run: {REGENERATE_COMMAND}"


def test_page_has_no_backslashes_or_mermaid() -> None:
    text = render_markdown()
    assert "\\" not in text
    assert "mermaid" not in text.lower()
