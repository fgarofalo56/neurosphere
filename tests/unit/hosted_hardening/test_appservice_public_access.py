"""PRP-67 item 3: publicNetworkAccess is emitted explicitly at all three sites.

A null would leave a manually Disabled site Disabled on redeploy; with the default parameters the
compiled template must carry ``Enabled`` for the API, workers and frontend sites.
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

SITE_PARAMS = {
    "api": "apiPublicNetworkAccess",
    "workers": "workersPublicNetworkAccess",
    "web": "frontendPublicNetworkAccess",
}


def _build() -> dict[str, Any]:
    exe = shutil.which("az")
    assert exe is not None, "az CLI is not installed; this test must run where az is available"
    # Absolute executable from shutil.which plus a fixed argv list; no shell.
    proc = subprocess.run(
        [exe, "bicep", "build", "--file", str(APPSERVICE), "--stdout"],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)  # type: ignore[no-any-return]


def test_default_parameters_carry_enabled_for_all_three_sites() -> None:
    arm = _build()
    resources = arm["resources"]
    sites = [
        r
        for r in (list(resources.values()) if isinstance(resources, dict) else resources)
        if r["type"] == "Microsoft.Web/sites"
    ]
    assert len(sites) == 3
    seen: dict[str, str] = {}
    for site in sites:
        match = re.search(r"\{0\}-(\w+)'", site["name"])
        assert match is not None, site["name"]
        suffix = match.group(1)
        expression = site["properties"]["publicNetworkAccess"]
        # Emitted as the parameter itself, never a conditional that yields null.
        assert expression == f"[parameters('{SITE_PARAMS[suffix]}')]"
        assert "null" not in expression
        seen[suffix] = arm["parameters"][SITE_PARAMS[suffix]]["defaultValue"]
    assert seen == {"api": "Enabled", "workers": "Enabled", "web": "Enabled"}
