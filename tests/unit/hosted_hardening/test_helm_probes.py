"""PRP-67 item 2: the Helm chart renders the API /readyz dependency targets (NS_PROBE_*).

Runs ``helm template`` with the CI values. A missing ``helm`` fails the test (CI has helm).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "infra" / "helm"
CI_VALUES = CHART / "ci" / "values-ci.yaml"

PROBE_KEYS = ("NS_PROBE_COSMOS_URL", "NS_PROBE_EVENTHUBS_HOSTPORT", "NS_PROBE_BLOB_HOSTPORT")
EMPTY_PROBES = (
    "--set",
    "probes.required=false",
    "--set",
    "probes.cosmosUrl=",
    "--set",
    "probes.eventHubsHostPort=",
    "--set",
    "probes.blobHostPort=",
)


def _helm(*extra: str) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("helm")
    assert exe is not None, "helm is not installed; this test must run where helm is available"
    # Absolute executable from shutil.which plus a fixed argv list; no shell.
    return subprocess.run(
        [exe, "template", "neurosphere", str(CHART), "-f", str(CI_VALUES), *extra],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=120,
    )


def _env_by_component(*extra: str) -> dict[str, dict[str, str]]:
    proc = _helm(*extra)
    assert proc.returncode == 0, proc.stderr
    out: dict[str, dict[str, str]] = {}
    for doc in yaml.safe_load_all(proc.stdout):
        if not doc or doc.get("kind") != "Deployment":
            continue
        component = doc["metadata"]["labels"]["app.kubernetes.io/component"]
        container: dict[str, Any] = doc["spec"]["template"]["spec"]["containers"][0]
        out[component] = {e["name"]: e.get("value", "") for e in container.get("env", [])}
    return out


def test_ci_values_render_all_probes_on_the_api_only() -> None:
    env = _env_by_component()
    assert {k: env["api"][k] for k in PROBE_KEYS} == {
        "NS_PROBE_COSMOS_URL": "https://cosmos.example.invalid:443/",
        "NS_PROBE_EVENTHUBS_HOSTPORT": "eventhubs.example.invalid:5671",
        "NS_PROBE_BLOB_HOSTPORT": "blob.example.invalid:443",
    }
    for key in PROBE_KEYS:
        assert env["api"][key]
        assert "localhost" not in env["api"][key].lower()
    for component in ("workers", "frontend"):
        assert not [k for k in env[component] if k.startswith("NS_PROBE_")], component


def test_defaults_render_no_probe_settings() -> None:
    env = _env_by_component(*EMPTY_PROBES)
    for component, settings in env.items():
        assert not [k for k in settings if k.startswith("NS_PROBE_")], component


def test_partial_values_render_only_the_set_ones() -> None:
    env = _env_by_component(
        "--set",
        "probes.required=false",
        "--set",
        "probes.cosmosUrl=",
        "--set",
        "probes.eventHubsHostPort=",
    )
    assert [k for k in env["api"] if k.startswith("NS_PROBE_")] == ["NS_PROBE_BLOB_HOSTPORT"]


def test_required_with_an_empty_value_fails_naming_it() -> None:
    proc = _helm("--set", "probes.eventHubsHostPort=")
    assert proc.returncode != 0
    assert "probes.required is true but probes.eventHubsHostPort is empty" in proc.stderr


def test_required_with_localhost_fails() -> None:
    proc = _helm("--set", "probes.blobHostPort=localhost:10000")
    assert proc.returncode != 0
    assert "probes.blobHostPort points at localhost" in proc.stderr


def test_required_with_all_empty_fails() -> None:
    proc = _helm(
        "--set",
        "probes.cosmosUrl=",
        "--set",
        "probes.eventHubsHostPort=",
        "--set",
        "probes.blobHostPort=",
    )
    assert proc.returncode != 0
    assert "probes.required is true but" in proc.stderr


def test_required_matches_the_host_not_a_substring() -> None:
    proc = _helm(
        "--set",
        "probes.blobHostPort=mylocalhost.example.invalid:443",
        "--set",
        "probes.cosmosUrl=https://localhost-cosmos.example.invalid:443/",
    )
    assert proc.returncode == 0, proc.stderr


def test_required_rejects_every_loopback_host_form() -> None:
    cases = [
        "LOCALHOST:10000",
        "localhost",
        "127.0.0.1:10000",
        "[::1]:10000",
        "::1",
        "http://user@Localhost:8081/",
        "https://127.0.0.1:8081/path",
    ]
    for value in cases:
        proc = _helm("--set", f"probes.blobHostPort={value}")
        assert proc.returncode != 0, value
        assert "probes.blobHostPort points at localhost" in proc.stderr, value
