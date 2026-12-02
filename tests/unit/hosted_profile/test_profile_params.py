"""PRP-82 item 1: the ``hostedProfile`` parameter of ``infra/demo/main.bicep``.

Structure is asserted on the ARM from ``az bicep build``; behaviour (the guards, the resolved
app settings, baseline identity) is asserted on ``bicep snapshot``, which evaluates the template
with real parameter values. Bicep cannot evaluate parameter values at build time, so a guard is
a ``fail()`` that fires at what-if or deploy; the snapshot is the offline stand-in for that step.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from .conftest import (
    DEMO_BASE,
    DEMO_MAIN,
    EVERYTHING_ON,
    ROOT,
    TWIN_MAIN,
    SnapshotFailedError,
    compile_bicep,
    requires_az,
    requires_snapshot,
    site_settings,
    snapshot,
)

PARAM_FILES = (
    ROOT / "infra" / "demo" / "main.bicepparam",
    ROOT / "infra" / "appservice" / "main.bicepparam",
)
CONNECTOR_ROLES = ("foundry_discovery", "gateway_poll", "billing_export", "azure_monitor_ai")
# Names that mean a credential. NS_AUTH_PSEUDONYM_KEY is a Key Vault reference, never a value.
SECRET_NAME = re.compile(r"key|secret|password|token|connection|credential|sas", re.IGNORECASE)
SECRET_NAME_ALLOWED = {
    "NS_AUTH_PSEUDONYM_KEY",
    "NS_ARCHIVE_PSEUDONYM_KEY",
    "NS_AUTH_PSEUDONYM_KEY_REFERENCE",
    "pseudonymSecretName",
    "pseudonymSecret",
    "pseudonymSecretUri",
    "keyVaultDnsZoneId",
    "keyVaultName",
    "keyVaultNameValue",
    "keyVaultReferences",
    "keyVaultPlainSettings",
    "keyVaultSecretUris",
    "keyVault",
    "keyVaultRbac",
    "keyVaultEndpoint",
    "deployKeyVault",
    "kvSettings",
    "kvRefSettings",
}
SECRET_VALUE = re.compile(
    r"AccountKey=|SharedAccessKey=|SharedAccessSignature|listKeys|listSecrets|"
    r"listConnectionStrings|Endpoint=sb://|-----BEGIN",
    re.IGNORECASE,
)
PROFILE_VARIABLES = (
    "everythingOn",
    "profileChecks",
    "profileConnectorRoles",
    "apiMcpUrl",
    "profileApiSettings",
    "profileWorkerSettings",
    "profileSearchSettings",
)

pytestmark = requires_az


@pytest.fixture(scope="module")
def demo() -> dict[str, Any]:
    return compile_bicep(DEMO_MAIN)


@pytest.fixture(scope="module")
def twin() -> dict[str, Any]:
    return compile_bicep(TWIN_MAIN)


def _names(text: str) -> set[str]:
    return set(re.findall(r"NS_[A-Z0-9_]+", text))


# --- the parameter --------------------------------------------------------------------------


@pytest.mark.parametrize("which", ["demo", "twin"])
def test_hosted_profile_parameter_defaults_to_baseline(
    which: str, demo: dict[str, Any], twin: dict[str, Any]
) -> None:
    spec = {"demo": demo, "twin": twin}[which]["parameters"]["hostedProfile"]
    assert spec["defaultValue"] == "baseline"
    assert spec["allowedValues"] == ["baseline", "everything-on"]
    assert spec["metadata"]["description"]


def test_param_files_carry_the_baseline_placeholder() -> None:
    for path in PARAM_FILES:
        text = path.read_text(encoding="utf-8")
        assert "param hostedProfile = 'baseline'" in text, path.name
        assert "everything-on'" not in text.replace("param hostedProfile = 'baseline'", ""), (
            path.name,
            "the committed param files stay on baseline; the operator selects everything-on",
        )


def test_profile_composes_existing_parameters_and_adds_only_one(demo: dict[str, Any]) -> None:
    """No second copy of the PRP-58/139 parameters: the only new parameter is hostedProfile."""
    params = set(demo["parameters"])
    for existing in (
        "dataMode",
        "customerId",
        "connectorRoles",
        "recommendationsEnabled",
        "searchProvider",
        "searchService",
        "copilotMode",
        "writeTargetsFromStore",
    ):
        assert existing in params
    assert not {p for p in params if p.lower().startswith(("everything", "profile"))}
    assert "hostedProfile" in params


# --- everything-on settings (structure) -----------------------------------------------------


def test_everything_on_settings_are_in_the_template(demo: dict[str, Any]) -> None:
    variables = demo["variables"]
    api = variables["profileApiSettings"]
    assert variables["everythingOn"] == "[equals(parameters('hostedProfile'), 'everything-on')]"
    assert _names(api) == {
        "NS_SCAN_ENABLED",
        "NS_LIFECYCLE_MODE",
        "NS_MCP_RESOURCE_SERVER_URL",
    }
    assert "'NS_LIFECYCLE_MODE', 'dry_run'" in api
    assert "variables('apiMcpUrl')" in api
    assert variables["apiMcpUrl"] == "[format('{0}/mcp', variables('apiUpstream'))]"
    assert "NS_LIFECYCLE_MODE" in variables["profileWorkerSettings"]
    assert "'NS_SEARCH_PROVIDER'" in variables["profileSearchSettings"]
    assert "'azure'" in variables["profileSearchSettings"]
    assert "'fixture'" in variables["profileSearchSettings"]  # the visible fallback
    # The profile reuses the PRP-58 switches instead of redefining them.
    assert variables["apiSettings"]["NS_INGEST_PRODUCER_STORE"] == "true"
    assert variables["apiSettings"]["NS_COPILOT_MODE"] == "[parameters('copilotMode')]"
    assert "variables('everythingOn')" in variables["recommendationsSettings"]
    assert "'NS_WORKER_REC_SOURCE', 'archive'" in variables["recommendationsSettings"]
    roles = variables["workerRoles"]
    assert "variables('profileConnectorRoles')" in roles
    assert "'recommendations'" in roles
    for role in CONNECTOR_ROLES:
        assert f"'{role}'" in variables["profileConnectorRoles"]
    # Folded into the sites that read them.
    assert "variables('profileApiSettings')" in variables["apiSettingsWithWriteTargets"]
    assert "variables('profileSearchSettings')" in variables["apiSettingsWithWriteTargets"]
    assert "variables('profileWorkerSettings')" in variables["workersBaseSettings"]


def test_write_targets_and_deploy_apply_are_not_part_of_the_profile(demo: dict[str, Any]) -> None:
    profile_text = " ".join(str(demo["variables"][name]) for name in PROFILE_VARIABLES)
    assert "NS_WRITE_TARGETS_FROM_STORE" not in profile_text
    assert "NS_DEPLOY_APPLY_ENABLED" not in profile_text
    assert "recorded" not in json.dumps(demo["parameters"]["copilotMode"])
    assert "recorded" not in profile_text


def test_guards_are_in_the_compiled_template(demo: dict[str, Any]) -> None:
    checks = demo["variables"]["profileChecks"]
    assert checks.startswith("[if(not(variables('everythingOn')), 'baseline',")
    assert checks.count("fail('") == 4
    assert "empty(parameters('copilotEndpoint'))" in checks
    assert "needs a non-empty copilotEndpoint" in checks
    assert "equals(parameters('copilotMode'), 'disabled')" in checks
    assert "not(equals(parameters('dataMode'), 'real-tenant'))" in checks
    assert "only on dataMode real-tenant" in checks
    assert "equals(parameters('customerId'), 'synthco')" in checks
    assert "never the synthetic synthco" in checks
    # A guard nobody reads is no guard: the scan switch reads the check result.
    assert "variables('profileChecks')" in demo["variables"]["profileApiSettings"]
    assert "variables('profileApiSettings')" in demo["variables"]["apiSettingsWithWriteTargets"]


# --- no key, secret or connection string ----------------------------------------------------


def test_profile_names_and_values_hold_no_secret(
    demo: dict[str, Any], twin: dict[str, Any]
) -> None:
    profile_text = " ".join(str(demo["variables"][name]) for name in PROFILE_VARIABLES)
    profile_text += " " + " ".join(
        str(twin["variables"][name])
        for name in (
            "profileApiSettings",
            "lifecycleSettings",
            "everythingOnWorkerRoles",
            "profileWorkerRoles",
            "effectiveRecommendationsSource",
        )
    )
    assert not SECRET_VALUE.search(profile_text)
    for name in _names(profile_text):
        assert not SECRET_NAME.search(name), name
    for template in (demo, twin):
        for name in [*template["parameters"], *template["outputs"]]:
            if name not in SECRET_NAME_ALLOWED:
                assert not SECRET_NAME.search(name), name
        assert not SECRET_VALUE.search(json.dumps(template["outputs"]))
        for spec in template["parameters"].values():
            assert not SECRET_VALUE.search(str(spec.get("defaultValue", "")))
    assert not SECRET_VALUE.search(DEMO_MAIN.read_text(encoding="utf-8"))
    assert not SECRET_VALUE.search(TWIN_MAIN.read_text(encoding="utf-8"))


# --- behaviour (evaluated template) ---------------------------------------------------------


@requires_snapshot
def test_everything_on_renders_the_profile_settings(scratch_dir: Path) -> None:
    resources = snapshot(scratch_dir, DEMO_MAIN, {**DEMO_BASE, **EVERYTHING_ON}, "on_ok")
    api = site_settings(resources, "api")
    workers = site_settings(resources, "workers")
    mcp_url = api["NS_MCP_RESOURCE_SERVER_URL"]
    assert mcp_url == "https://nsdemo-api.sites.example/mcp"  # the API host, never the web host
    assert "-web" not in mcp_url
    # Unset on purpose: the server defaults the MCP audience to the resource URL (never REST's).
    assert "NS_MCP_AUDIENCES" not in api
    assert api["NS_AUTH_AUDIENCES"] == "client-x"
    assert api["NS_INGEST_PRODUCER_STORE"] == "true"
    assert api["NS_SCAN_ENABLED"] == "true"
    assert api["NS_LIFECYCLE_MODE"] == "dry_run"
    assert api["NS_SEARCH_PROVIDER"] == "azure"
    assert api["NS_SEARCH_SERVICE"] == "search-x"
    assert api["NS_COPILOT_MODE"] == "approved_endpoint"
    assert api["NS_HOSTED_DATA_MODE"] == "real-tenant"
    assert api["NS_AUTH_CUSTOMER_ID"] == "acme"
    assert "NS_WRITE_TARGETS_FROM_STORE" not in api
    assert "NS_DEPLOY_APPLY_ENABLED" not in api
    roles = workers["NS_WORKER_ROLES"].split(",")
    assert len(roles) == len(set(roles))
    for role in ("ingestion", "lifecycle", "evaluation", "recommendations", *CONNECTOR_ROLES):
        assert role in roles
    assert workers["NS_WORKER_REC_SOURCE"] == "archive"
    assert workers["NS_LIFECYCLE_MODE"] == "dry_run"
    assert workers["NS_API_BASE_URL"] == "https://nsdemo-api.sites.example"
    assert "NS_WRITE_TARGETS_FROM_STORE" not in workers
    for value in (*api.values(), *workers.values()):
        assert not SECRET_VALUE.search(value)


@requires_snapshot
@pytest.mark.parametrize(
    ("label", "overrides"),
    [("baseline", {}), ("everything_on", EVERYTHING_ON)],
)
def test_no_app_setting_value_starts_with_a_bracket(
    scratch_dir: Path, label: str, overrides: dict[str, Any]
) -> None:
    """A runtime string starting with '[' is re-read as an ARM expression in the nested app-service
    module and fails the deployment (InvalidTemplate, 2026-12-02: NS_MCP_AUDIENCES as a JSON list).
    ``bicep snapshot`` does not model that re-evaluation, so the rendered values are checked here.
    Expressions the snapshot cannot resolve (``reference()``, ``environment()``) stay as
    ``[fn(...)]`` text and are fine; a resolved value that is a JSON array literal is the trap."""
    resources = snapshot(scratch_dir, DEMO_MAIN, {**DEMO_BASE, **overrides}, f"bracket_{label}")
    for site in ("api", "workers", "web"):
        settings = site_settings(resources, site)
        bad = sorted(name for name, value in settings.items() if _is_json_array(value))
        assert not bad, f"{site}: {bad}"


def _is_json_array(value: str) -> bool:
    if not value.lstrip().startswith("["):
        return False
    try:
        return isinstance(json.loads(value), list)
    except ValueError:
        return False


@requires_snapshot
def test_empty_search_service_falls_back_to_fixture_visibly(scratch_dir: Path) -> None:
    params = {**DEMO_BASE, **EVERYTHING_ON, "searchService": "''"}
    api = site_settings(snapshot(scratch_dir, DEMO_MAIN, params, "on_fixture"), "api")
    assert api["NS_SEARCH_PROVIDER"] == "fixture"
    assert "NS_SEARCH_SERVICE" not in api


@requires_snapshot
@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"copilotEndpoint": "''"}, "non-empty copilotEndpoint"),
        ({"copilotMode": "'disabled'"}, "not disabled"),
        ({"dataMode": "'demo'"}, "only on dataMode real-tenant"),
        ({"customerId": "'synthco'"}, "never the synthetic synthco"),
    ],
)
def test_everything_on_guards_fail_with_a_clear_message(
    scratch_dir: Path, override: dict[str, str], message: str
) -> None:
    params = {**DEMO_BASE, **EVERYTHING_ON, **override}
    with pytest.raises(SnapshotFailedError) as raised:
        snapshot(scratch_dir, DEMO_MAIN, params, "guard_" + re.sub(r"\W+", "_", message))
    assert "hostedProfile everything-on" in str(raised.value)
    assert message in str(raised.value)


@requires_snapshot
def test_baseline_ignores_the_guards_and_renders_no_profile_setting(scratch_dir: Path) -> None:
    # Demo data, the synthetic customer and an empty copilot endpoint are all valid on baseline.
    params = {**DEMO_BASE, "copilotEndpoint": "''"}
    resources = snapshot(scratch_dir, DEMO_MAIN, params, "baseline_ok")
    api = site_settings(resources, "api")
    workers = site_settings(resources, "workers")
    for name in ("NS_SCAN_ENABLED", "NS_LIFECYCLE_MODE", "NS_MCP_RESOURCE_SERVER_URL"):
        assert name not in api, name
    assert "NS_MCP_AUDIENCES" not in api
    assert "NS_LIFECYCLE_MODE" not in workers
    assert "NS_WORKER_REC_SOURCE" not in workers
    assert api["NS_SEARCH_PROVIDER"] == "fixture"
    assert api["NS_COPILOT_MODE"] == "disabled"
    assert api["NS_AUTH_CUSTOMER_ID"] == "synthco"
    assert workers["NS_WORKER_ROLES"] == (
        "ingestion,projections,aggregates,actions,hitl_timers,lifecycle,evaluation"
    )
