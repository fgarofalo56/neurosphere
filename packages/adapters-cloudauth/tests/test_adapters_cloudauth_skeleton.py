"""Skeleton checks for neurosphere-adapters-cloudauth (PRP-87 item 1)."""

import importlib
import importlib.metadata
import subprocess
import sys

from neurosphere_core.platform.registry import ENTRY_POINT_GROUP, BackendRegistry, PortName

MODULE = "neurosphere_adapters_cloudauth"
ENTRY = "cloudauth"


def test_module_imports() -> None:
    assert importlib.import_module(MODULE + ".registration") is not None


def test_register_serves_every_target_but_azure() -> None:
    registration = importlib.import_module(MODULE + ".registration")
    registry = BackendRegistry()
    registration.register(registry)
    for target in importlib.import_module("neurosphere_core.platform._names").DeploymentTarget:
        backends = registry.for_target(target)
        served = {port for port in PortName if backends.supports(port)}
        ours = {PortName.secret_reader, PortName.token_provider}
        assert served == (set() if target.value == "azure" else ours)


def test_entry_point_is_declared() -> None:
    eps = importlib.metadata.distribution("neurosphere-adapters-cloudauth").entry_points
    matches = [e for e in eps if e.group == ENTRY_POINT_GROUP and e.name == ENTRY]
    assert [e.value for e in matches] == [MODULE + ".registration:register"]


def test_import_loads_no_vendor_sdk() -> None:
    vendors = {"asyncpg", "aiokafka", "aiobotocore", "botocore", "boto3"}
    code = (
        "import sys, " + MODULE + ", " + MODULE + ".registration;"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in " + repr(vendors) + " "
        "or m.startswith('google.cloud') or m.startswith('google.auth'));"
        "print(bad[:5]); raise SystemExit(1 if bad else 0)"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [sys.executable, "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
