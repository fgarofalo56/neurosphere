"""The port inventory names the PostgreSQL stores, and each name is the class it claims to be."""

from __future__ import annotations

import importlib

import pytest
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.inventory import PORTS, PortSpec

PREFIX = "neurosphere_adapters_postgres."
NON_AZURE = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)


def _postgres(spec: PortSpec, target: DeploymentTarget) -> tuple[str, ...]:
    return tuple(p for p in spec.implementations.get(target, ()) if p.startswith(PREFIX))


SERVED = [spec for spec in PORTS if _postgres(spec, DeploymentTarget.KUBERNETES)]


def test_the_foundation_ports_are_listed() -> None:
    assert {spec.name.value for spec in SERVED} >= {
        "catalog_backend",
        "catalog_repository",
        "review_queue",
        "policy_store",
        "policy_admin_store",
        "revocation_store",
        "revocation_reader",
        "audit_store",
        "admin_config_store",
    }


@pytest.mark.parametrize("spec", SERVED, ids=lambda spec: spec.name.value)
def test_each_listed_store_is_a_class_and_serves_every_portable_target(spec: PortSpec) -> None:
    paths = _postgres(spec, DeploymentTarget.KUBERNETES)
    assert all(_postgres(spec, target) == paths for target in NON_AZURE)
    assert _postgres(spec, DeploymentTarget.AZURE) == ()
    for dotted in paths:
        module, _, name = dotted.rpartition(".")
        assert isinstance(getattr(importlib.import_module(module), name), type)
