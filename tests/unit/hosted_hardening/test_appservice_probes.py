"""PRP-67 item 2: App Service probe parameters map to NS_PROBE_* on the API site only.

``az bicep build`` needs no login. A missing ``az`` fails the test (the CI bicep job has it).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
APPSERVICE = ROOT / "infra" / "appservice" / "main.bicep"
DEMO = ROOT / "infra" / "demo" / "main.bicep"

PARAM_TO_KEY = {
    "probeCosmosUrl": "NS_PROBE_COSMOS_URL",
    "probeEventHubsHostPort": "NS_PROBE_EVENTHUBS_HOSTPORT",
    "probeBlobHostPort": "NS_PROBE_BLOB_HOSTPORT",
}


def _build(path: Path) -> dict[str, Any]:
    exe = shutil.which("az")
    assert exe is not None, "az CLI is not installed; this test must run where az is available"
    # Absolute executable from shutil.which plus a fixed argv list; no shell.
    proc = subprocess.run(
        [exe, "bicep", "build", "--file", str(path), "--stdout"],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)  # type: ignore[no-any-return]


def _suffix(name: str) -> str:
    """Name part after the prefix in ``[format('{0}-api', ...)]``."""
    match = re.search(r"\{0\}-([\w-]+)'", name)
    assert match is not None, name
    return match.group(1)


def _resources(arm: dict[str, Any]) -> list[dict[str, Any]]:
    res = arm["resources"]
    return list(res.values()) if isinstance(res, dict) else list(res)


def _site_settings(arm: dict[str, Any]) -> dict[str, str]:
    """Site name suffix (api, workers, web) to the app settings ARM expression."""
    out: dict[str, str] = {}
    for res in _resources(arm):
        if res["type"] == "Microsoft.Web/sites":
            suffix = _suffix(res["name"])
            out[suffix] = res["properties"]["siteConfig"]["appSettings"]
    return out


def test_parameters_default_empty() -> None:
    arm = _build(APPSERVICE)
    for param in PARAM_TO_KEY:
        assert arm["parameters"][param]["type"] == "string"
        assert arm["parameters"][param]["defaultValue"] == ""


def test_probe_settings_are_conditional_on_each_parameter() -> None:
    arm = _build(APPSERVICE)
    expr = arm["variables"]["probeSettings"]
    for param, key in PARAM_TO_KEY.items():
        assert f"if(empty(parameters('{param}'))" in expr
        assert f"createObject('name', '{key}', 'value', parameters('{param}'))" in expr


def test_probe_settings_reach_the_api_site_only() -> None:
    settings = _site_settings(_build(APPSERVICE))
    assert set(settings) == {"api", "workers", "web"}
    assert "variables('probeSettings')" in settings["api"]
    assert "variables('probeSettings')" not in settings["workers"]
    assert "variables('probeSettings')" not in settings["web"]
    for expression in settings.values():
        assert "NS_PROBE_" not in expression


def test_demo_template_passes_the_parameters_on_the_second_pass_only() -> None:
    arm = _build(DEMO)
    passes = {
        _suffix(res["name"]): res["properties"]["parameters"]
        for res in _resources(arm)
        if res["type"] == "Microsoft.Resources/deployments" and "appservice" in res["name"]
    }
    assert set(passes) == {"appservice-bootstrap", "appservice"}
    for param in PARAM_TO_KEY:
        assert param not in passes["appservice-bootstrap"]
        assert param in passes["appservice"]
        assert passes["appservice"][param]["value"]
    # The key is carried by the new parameters only, so it is never emitted twice.
    assert "NS_PROBE_" not in json.dumps(arm["variables"]["apiSettingsWithWriteTargets"])
    assert "apiProbeSettings" not in json.dumps(arm)
