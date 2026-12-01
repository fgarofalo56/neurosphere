"""PRP-67 follow-up (#454): App Service site settings are unique by name, last source wins.

Evaluates the real template with ``az bicep snapshot`` (no login; resolves the predicted
resources from a .bicepparam), so the assertions see the settings a deployment would carry.
A missing ``az`` fails the test (the CI bicep job has it).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
APPSERVICE = ROOT / "infra" / "appservice" / "main.bicep"

BASE_PARAMS = """using './main.bicep'
param namePrefix = 'uniq'
param imageRegistry = 'registry.example.invalid'
param imageTag = '0.1.0'
param apiRepository = 'neurosphere/api'
param workersRepository = 'neurosphere/workers'
param frontendRepository = 'neurosphere/frontend'
"""

OVERRIDES = """param commonAppSettings = { NS_DUP: 'common', NS_COMMON_ONLY: 'c' }
param keyVaultSecretUris = { NS_KV_SECRET: 'https://vault.example.invalid/secrets/s/1' }
param apiAppSettings = { NS_DUP: 'api', WEBSITES_PORT: '9000', NS_KV_SECRET: 'plain' }
param workersAppSettings = { NS_DUP: 'workers' }
param frontendAppSettings = { WEBSITES_PORT: '9090', NS_FE: 'f' }
param probeCosmosUrl = 'https://cosmos.example.invalid:443/'
"""


def _snapshot(tmp_path: Path, extra: str) -> dict[str, list[dict[str, str]]]:
    exe = shutil.which("az")
    assert exe is not None, "az CLI is not installed; this test must run where az is available"
    shutil.copy(APPSERVICE, tmp_path / "main.bicep")
    param = tmp_path / "t.bicepparam"
    param.write_text(BASE_PARAMS + extra, encoding="utf-8")
    # Absolute executable from shutil.which plus a fixed argv list; no shell.
    proc = subprocess.run(
        [
            exe,
            "bicep",
            "snapshot",
            "--file",
            str(param),
            "--subscription-id",
            "00000000-0000-0000-0000-000000000000",
            "--resource-group",
            "rg-test",
            "--location",
            "eastus",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    snap = json.loads((tmp_path / "t.snapshot.json").read_text(encoding="utf-8"))
    out: dict[str, list[dict[str, str]]] = {}
    for res in snap["predictedResources"]:
        if res["type"] == "Microsoft.Web/sites":
            suffix = res["name"].rsplit("-", 1)[1]
            out[suffix] = res["properties"]["siteConfig"]["appSettings"]
    return out


@pytest.fixture(scope="module")
def sites(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[dict[str, str]]]:
    return _snapshot(tmp_path_factory.mktemp("uniq"), OVERRIDES)


def _by_name(settings: list[dict[str, str]]) -> dict[str, str]:
    return {s["name"]: s["value"] for s in settings}


def test_every_site_has_unique_names(sites: dict[str, list[dict[str, str]]]) -> None:
    assert set(sites) == {"api", "workers", "web"}
    for site, settings in sites.items():
        names = [s["name"] for s in settings]
        assert len(names) == len(set(names)), site


def test_api_duplicate_name_yields_one_setting_with_the_extra_value(
    sites: dict[str, list[dict[str, str]]],
) -> None:
    api = [s for s in sites["api"] if s["name"] == "NS_DUP"]
    assert api == [{"name": "NS_DUP", "value": "api"}]
    # The fixed first-source WEBSITES_PORT is overridden by apiAppSettings, once.
    assert [s for s in sites["api"] if s["name"] == "WEBSITES_PORT"] == [
        {"name": "WEBSITES_PORT", "value": "9000"}
    ]


def test_workers_and_frontend_follow_their_own_extras(
    sites: dict[str, list[dict[str, str]]],
) -> None:
    assert _by_name(sites["workers"])["NS_DUP"] == "workers"
    assert _by_name(sites["workers"])["WEBSITES_PORT"] == "8090"
    web = _by_name(sites["web"])
    assert web["WEBSITES_PORT"] == "9090"
    assert web["NS_FE"] == "f"
    assert "NS_DUP" not in web


def test_non_duplicate_values_pass_through_unchanged(
    sites: dict[str, list[dict[str, str]]],
) -> None:
    api = _by_name(sites["api"])
    assert api["NS_COMMON_ONLY"] == "c"
    assert api["NS_PROBE_COSMOS_URL"] == "https://cosmos.example.invalid:443/"
    assert api["WEBSITES_ENABLE_APP_SERVICE_STORAGE"] == "false"


def test_key_vault_reference_survives_unchanged(tmp_path: Path) -> None:
    only_kv = (
        "param keyVaultSecretUris = { NS_KV_SECRET: 'https://vault.example.invalid/secrets/s/1' }\n"
    )
    api = _by_name(_snapshot(tmp_path, only_kv)["api"])
    assert api["NS_KV_SECRET"] == (
        "@Microsoft.KeyVault(SecretUri=https://vault.example.invalid/secrets/s/1)"
    )
