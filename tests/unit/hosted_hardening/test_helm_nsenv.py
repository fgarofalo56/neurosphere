"""PRP-67 follow-up (#452): the Helm chart requires env.NS_ENV like env.NS_CLOUD.

Runs ``helm template``. A missing ``helm`` fails the test (CI has helm).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "infra" / "helm"
CI_VALUES = CHART / "ci" / "values-ci.yaml"
GOV_VALUES = CHART / "values-government.yaml"


def _helm(*args: str) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("helm")
    assert exe is not None, "helm is not installed; this test must run where helm is available"
    # Absolute executable from shutil.which plus a fixed argv list; no shell.
    return subprocess.run(
        [exe, "template", "neurosphere", str(CHART), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=120,
    )


def _api_env(proc: subprocess.CompletedProcess[str]) -> dict[str, str]:
    assert proc.returncode == 0, proc.stderr
    for doc in yaml.safe_load_all(proc.stdout):
        if doc and doc.get("kind") == "Deployment":
            if doc["metadata"]["labels"]["app.kubernetes.io/component"] == "api":
                container: dict[str, Any] = doc["spec"]["template"]["spec"]["containers"][0]
                return {e["name"]: e.get("value", "") for e in container["env"]}
    raise AssertionError("no api deployment rendered")


def test_ci_values_set_ns_env_and_render() -> None:
    values = yaml.safe_load(CI_VALUES.read_text(encoding="utf-8"))
    assert values["env"]["NS_ENV"] == "prod"
    assert _api_env(_helm("-f", str(CI_VALUES)))["NS_ENV"] == "prod"


def test_government_values_render() -> None:
    assert _api_env(_helm("-f", str(GOV_VALUES)))["NS_ENV"] == "prod"


def test_missing_ns_env_fails_with_the_message() -> None:
    # CI values minus NS_ENV: env is replaced wholesale with only NS_CLOUD.
    proc = _helm("-f", str(CI_VALUES), "--set", "env.NS_ENV=null")
    assert proc.returncode != 0
    assert "env.NS_ENV is required" in proc.stderr
    assert "prod for a hosted install" in proc.stderr


def test_empty_ns_env_fails() -> None:
    proc = _helm("-f", str(CI_VALUES), "--set", "env.NS_ENV=")
    assert proc.returncode != 0
    assert "env.NS_ENV is required" in proc.stderr


@pytest.mark.parametrize("value", ["local", "prod", "staging"])
def test_any_non_empty_ns_env_renders(value: str) -> None:
    proc = _helm("-f", str(CI_VALUES), "--set", f"env.NS_ENV={value}")
    assert _api_env(proc)["NS_ENV"] == value


def test_missing_registry_still_reports_first() -> None:
    client = "serviceAccount.workloadIdentity.clientId=00000000-0000-0000-0000-000000000000"
    proc = _helm("--set", client, "--set", "env.NS_CLOUD=commercial")
    assert proc.returncode != 0
    assert "image.registry is required" in proc.stderr
