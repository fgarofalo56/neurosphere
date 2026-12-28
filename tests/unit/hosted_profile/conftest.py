"""Shared helpers for the PRP-82 hosted-profile Bicep tests.

Two ways to look at a template, both offline:

* ``compile_bicep`` builds the ARM with ``az bicep build`` (structure: variables, guards, names).
* ``snapshot`` runs ``bicep snapshot`` over a generated ``.bicepparam`` so the template is
  EVALUATED with real parameter values: a ``fail()`` guard shows up as a failed snapshot and the
  resolved site app settings can be read. Skipped when no Bicep CLI with ``snapshot`` is found.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
DEMO_MAIN = ROOT / "infra" / "demo" / "main.bicep"
TWIN_MAIN = ROOT / "infra" / "appservice" / "main.bicep"
SCRATCH = ROOT / "temp" / "hosted-profile-snapshots"

AZ = shutil.which("az")
requires_az = pytest.mark.skipif(AZ is None, reason="az CLI not on PATH; CI bicep job backstops")


def _bicep_cli() -> str | None:
    found = shutil.which("bicep")
    if found:
        return found
    for name in ("bicep.exe", "bicep"):
        candidate = Path.home() / ".azure" / "bin" / name
        if candidate.is_file():
            return str(candidate)
    return None


BICEP = _bicep_cli()
requires_snapshot = pytest.mark.skipif(
    BICEP is None, reason="no Bicep CLI (bicep snapshot) found; the az bicep build tests still run"
)

# Placeholders for the hub resource ids; the shape is all the template reads (the last segment of
# the web apps zone id is the site host suffix).
_ZONE = "/subscriptions/s/resourceGroups/r/providers/Microsoft.Network/privateDnsZones/"
_SUBNET = "/subscriptions/s/resourceGroups/r/providers/Microsoft.Network/virtualNetworks/v/subnets/"
DEMO_BASE: dict[str, str] = {
    "imageTag": "'x'",
    "integrationSubnetId": f"'{_SUBNET}a'",
    "privateEndpointSubnetId": f"'{_SUBNET}b'",
    "cosmosDnsZoneId": f"'{_ZONE}privatelink.cosmos.example'",
    "eventHubsDnsZoneId": f"'{_ZONE}privatelink.hubs.example'",
    "blobDnsZoneId": f"'{_ZONE}privatelink.blob.example'",
    "webAppsDnsZoneId": f"'{_ZONE}privatelink.sites.example'",
    "keyVaultDnsZoneId": f"'{_ZONE}privatelink.vault.example'",
    "entraTenantId": "'tenant-x'",
    "entraClientId": "'client-x'",
    "copilotEndpoint": "'https://model.example.invalid'",
    "budgetStartDate": "'2026-12-01'",
    "budgetContactEmails": "[]",
    "tagOwner": "'owner-x'",
    "tagDeleteAfter": "'2027-01-01'",
    "deploymentId": "'dep-x'",
    "createdBy": "'tester'",
}
EVERYTHING_ON: dict[str, str] = {
    "hostedProfile": "'everything-on'",
    "dataMode": "'real-tenant'",
    "customerId": "'acme'",
    "copilotMode": "'approved_endpoint'",
    "searchService": "'search-x'",
}
TWIN_BASE: dict[str, str] = {
    "namePrefix": "'nsx'",
    "imageRegistry": "'registry.example'",
    "imageTag": "'1'",
}


def compile_bicep(path: Path) -> dict[str, Any]:
    """The compiled ARM template of ``path`` (fails the test when the build fails)."""
    assert AZ is not None
    proc = subprocess.run(
        [AZ, "bicep", "build", "--file", str(path), "--stdout"],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, f"az bicep build {path.name} failed:\n{proc.stderr}"
    parsed: dict[str, Any] = json.loads(proc.stdout)
    return parsed


@pytest.fixture(scope="session")
def scratch_dir() -> Iterator[Path]:
    # One folder per xdist worker: a worker that finishes first must not delete the files
    # another worker is still reading.
    own = SCRATCH / os.environ.get("PYTEST_XDIST_WORKER", "main")
    own.mkdir(parents=True, exist_ok=True)
    yield own
    shutil.rmtree(own, ignore_errors=True)


class SnapshotFailedError(Exception):
    """``bicep snapshot`` could not evaluate the template; ``args[0]`` is its message."""


def snapshot(
    scratch: Path, template: Path, params: dict[str, str], name: str
) -> list[dict[str, Any]]:
    """Predicted resources of ``template`` evaluated with ``params`` (Bicep literals)."""
    assert BICEP is not None
    rel = os.path.relpath(template, scratch).replace(os.sep, "/")
    lines = [f"using '{rel}'", ""] + [f"param {key} = {value}" for key, value in params.items()]
    param_file = scratch / f"{name}.bicepparam"
    param_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    proc = subprocess.run(
        [
            BICEP,
            "snapshot",
            str(param_file),
            "--mode",
            "overwrite",
            "--subscription-id",
            str(uuid.UUID(int=1)),
            "--resource-group",
            "rg-test",
            "--location",
            "centralus",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    if proc.returncode != 0:
        raise SnapshotFailedError(proc.stdout + proc.stderr)
    data = json.loads((scratch / f"{name}.snapshot.json").read_text(encoding="utf-8"))
    predicted: list[dict[str, Any]] = data["predictedResources"]
    return predicted


def site_settings(resources: list[dict[str, Any]], suffix: str) -> dict[str, str]:
    """Resolved app settings of the site whose name ends with ``-<suffix>`` (last pass wins)."""
    found: dict[str, str] = {}
    for res in resources:
        if res["type"] == "Microsoft.Web/sites" and str(res["name"]).endswith(f"-{suffix}"):
            settings = res["properties"]["siteConfig"]["appSettings"]
            if isinstance(settings, list):  # an unresolved expression stays a string
                found = {s["name"]: s["value"] for s in settings}
    assert found, f"no -{suffix} site in the snapshot"
    return found
