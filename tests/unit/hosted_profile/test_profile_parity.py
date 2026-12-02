"""PRP-82 item 1: the App Service twin exposes the same profile parameter and setting names.

``infra/demo/main.bicep`` composes the profile for the hosted demo and hands ``hostedProfile`` to
``infra/appservice/main.bicep``, which can also run alone. Both must render the same names; the
twin's extra ``mcpResourceServerUrl`` is how the demo hands it the API site URL.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from .conftest import (
    DEMO_BASE,
    DEMO_MAIN,
    EVERYTHING_ON,
    TWIN_BASE,
    TWIN_MAIN,
    compile_bicep,
    requires_az,
    requires_snapshot,
    site_settings,
    snapshot,
)

pytestmark = requires_az

PROFILE_NAMES_API = {
    "NS_SCAN_ENABLED",
    "NS_INGEST_PRODUCER_STORE",
    "NS_SEARCH_PROVIDER",
    "NS_SEARCH_SERVICE",
    "NS_LIFECYCLE_MODE",
    "NS_MCP_RESOURCE_SERVER_URL",
    "NS_MCP_AUDIENCES",
}
PROFILE_NAMES_WORKERS = {"NS_WORKER_ROLES", "NS_WORKER_REC_SOURCE", "NS_LIFECYCLE_MODE"}


@pytest.fixture(scope="module")
def demo() -> dict[str, Any]:
    return compile_bicep(DEMO_MAIN)


@pytest.fixture(scope="module")
def twin() -> dict[str, Any]:
    return compile_bicep(TWIN_MAIN)


def test_both_templates_declare_the_same_profile_parameter(
    demo: dict[str, Any], twin: dict[str, Any]
) -> None:
    for key in ("type", "defaultValue", "allowedValues"):
        assert demo["parameters"]["hostedProfile"][key] == twin["parameters"]["hostedProfile"][key]
    # The demo hands both profile inputs to both site passes (bootstrap and final).
    resources = demo["resources"]
    rows = list(resources.values()) if isinstance(resources, dict) else list(resources)
    passes = [
        r
        for r in rows
        if r["type"] == "Microsoft.Resources/deployments" and "appservice" in str(r["name"])
    ]
    assert len(passes) == 2
    for deployment in passes:
        params = deployment["properties"]["parameters"]
        assert params["hostedProfile"]["value"] == "[parameters('hostedProfile')]"
        assert "mcpResourceServerUrl" in params
        # The Bicep ternary compiles to a conditional whole-parameter object.
        assert "variables('apiMcpUrl')" in str(params["mcpResourceServerUrl"])
    assert "mcpResourceServerUrl" in twin["parameters"]
    assert twin["parameters"]["mcpResourceServerUrl"]["defaultValue"] == ""


def test_twin_template_text_renders_every_demo_profile_setting_name(
    demo: dict[str, Any], twin: dict[str, Any]
) -> None:
    variables = twin["variables"]
    twin_api = str(variables["profileApiSettings"]) + str(variables["lifecycleSettings"])
    twin_api += str(variables["ingestStoreSettings"]) + str(variables["searchSettings"])
    twin_workers = str(variables["workerDataPathSettings"]) + str(variables["lifecycleSettings"])
    for name in PROFILE_NAMES_API:
        assert name in twin_api, name
    for name in PROFILE_NAMES_WORKERS:
        assert name in twin_workers, name
    d = demo["variables"]
    demo_api = str(d["profileApiSettings"]) + str(d["profileSearchSettings"])
    demo_api += str(d["apiSettings"])
    demo_workers = str(d["workersBaseSettings"]) + str(d["recommendationsSettings"])
    demo_workers += str(d["profileWorkerSettings"])
    for name in PROFILE_NAMES_API - {"NS_SEARCH_SERVICE"}:  # the service name is a module param
        assert name in demo_api, name
    for name in PROFILE_NAMES_WORKERS:
        assert name in demo_workers, name
    # The profile settings reach the right site only.
    text = {site: _site_text(twin, site) for site in ("api", "workers")}
    assert "profileApiSettings" in text["api"] and "profileApiSettings" not in text["workers"]
    assert "lifecycleSettings" in text["api"] and "lifecycleSettings" in text["workers"]
    assert "workerDataPathSettings" in text["workers"]


def _site_text(arm: dict[str, Any], suffix: str) -> str:
    rows = arm["resources"]
    rows = list(rows.values()) if isinstance(rows, dict) else list(rows)
    texts = [
        str(r["properties"]["siteConfig"]["appSettings"])
        for r in rows
        if r["type"] == "Microsoft.Web/sites" and f"-{suffix}'" in str(r["name"])
    ]
    assert len(texts) == 1
    return texts[0]


@requires_snapshot
def test_demo_and_twin_render_the_same_profile_setting_names(scratch_dir: Path) -> None:
    demo_res = snapshot(scratch_dir, DEMO_MAIN, {**DEMO_BASE, **EVERYTHING_ON}, "parity_demo")
    twin_params = {
        **TWIN_BASE,
        "hostedProfile": "'everything-on'",
        "searchService": "'search-x'",
        "mcpResourceServerUrl": "'https://nsdemo-api.sites.example/mcp'",
    }
    twin_res = snapshot(scratch_dir, TWIN_MAIN, twin_params, "parity_twin")
    for site, names in (("api", PROFILE_NAMES_API), ("workers", PROFILE_NAMES_WORKERS)):
        demo_settings = site_settings(demo_res, site)
        twin_settings = site_settings(twin_res, site)
        assert names <= set(demo_settings), (site, names - set(demo_settings))
        assert names <= set(twin_settings), (site, names - set(twin_settings))
        for name in names:
            assert demo_settings[name] == twin_settings[name] or name == "NS_WORKER_ROLES", name
        # The twin alone adds no profile setting the demo does not render.
    twin_roles = set(site_settings(twin_res, "workers")["NS_WORKER_ROLES"].split(","))
    demo_roles = set(site_settings(demo_res, "workers")["NS_WORKER_ROLES"].split(","))
    assert twin_roles == demo_roles


@requires_snapshot
def test_twin_baseline_adds_no_profile_setting(scratch_dir: Path) -> None:
    resources = snapshot(scratch_dir, TWIN_MAIN, TWIN_BASE, "twin_baseline")
    api = site_settings(resources, "api")
    workers = site_settings(resources, "workers")
    for name in ("NS_SCAN_ENABLED", "NS_INGEST_PRODUCER_STORE", "NS_LIFECYCLE_MODE"):
        assert name not in api, name
    assert not {n for n in api if n.startswith("NS_MCP_")}
    assert api["NS_SEARCH_PROVIDER"] == "fixture"
    assert not {"NS_WORKER_ROLES", "NS_WORKER_REC_SOURCE", "NS_LIFECYCLE_MODE"} & set(workers)


@requires_snapshot
def test_twin_standalone_without_search_service_falls_back_to_fixture(scratch_dir: Path) -> None:
    params = {**TWIN_BASE, "hostedProfile": "'everything-on'"}
    api = site_settings(snapshot(scratch_dir, TWIN_MAIN, params, "twin_fixture"), "api")
    assert api["NS_SEARCH_PROVIDER"] == "fixture"
    assert "NS_MCP_RESOURCE_SERVER_URL" not in api  # no URL given, MCP stays off
