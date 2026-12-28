"""Optional customer-managed keys in the Bicep data modules (PRP-83 item 4).

Real ``az bicep build`` output, like ``tests/security/network/test_bicep_network.py``; skipped when
``az`` is absent (the CI bicep job is the backstop). No ``az deployment`` and no what-if runs here:
a live key deployment and the Azure Government availability check stay OPEN.

Default proof. ``default_baseline.json`` holds the compiled resource of each module from before the
key parameters existed. With the defaults:

* storage, Event Hubs and Search compile to a ``union`` of the baseline ``properties`` object and
  a gated object that is empty by default, so the key property is absent. It must never be sent
  as null: Storage refuses that (UnknownEncryptionKeySource, hosted deploy, 2026-12-23);
* Cosmos compiles to the baseline ``union(...)`` expression, byte for byte, with one more
  ``union`` argument that yields an empty object;
* none of the four gets a user-assigned ``identity`` unless the key gate holds.

Keyed proof. The documented property names for each service are present, behind the same gate.
Guards use the repo's deploy-time failure pattern (``v2GovernmentGuard`` in ``main.bicep``): a bad
combination looks up a missing key and cannot deploy.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
MODULES = ROOT / "infra" / "bicep" / "modules"
BASELINE: dict[str, dict[str, Any]] = json.loads(
    (Path(__file__).parent / "default_baseline.json").read_text(encoding="utf-8")
)
AZ = shutil.which("az")

#: module -> (resource type suffix, new property name in ``properties``)
NEW_PROPERTY = {"storage": "encryption", "eventhubs": "encryption", "search": "encryptionWithCmk"}
KEYED = ("cosmos", "storage", "eventhubs")


def _build(name: str) -> dict[str, Any]:
    if AZ is None:
        pytest.skip("az CLI not on PATH; the CI bicep job is the backstop")
    proc = subprocess.run(
        [AZ, "bicep", "build", "--file", str(MODULES / f"{name}.bicep"), "--stdout"],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def arm() -> dict[str, dict[str, Any]]:
    return {name: _build(name) for name in ("cosmos", "storage", "eventhubs", "search", "main")}


def _account(template: dict[str, Any], module: str) -> dict[str, Any]:
    resources = template["resources"]
    items = list(resources.values()) if isinstance(resources, dict) else list(resources)
    found = [r for r in items if r["type"] == BASELINE[module]["type"]]
    assert len(found) == 1, module
    return found[0]


def _account_text(template: dict[str, Any], module: str) -> str:
    """The compiled resource plus the ``cmkProperties`` variable that it merges in."""
    resource = _account(template, module)
    if module in NEW_PROPERTY:
        assert "variables('cmkProperties')" in resource["properties"], module
        return json.dumps([resource, template["variables"]["cmkProperties"]])
    return json.dumps(resource)


def _top_args(expression: str) -> list[str]:
    """Top-level comma-separated arguments of an ARM ``name(...)`` call (strings respected)."""
    open_at = expression.index("(")
    depth, quote, start, args = 0, False, open_at + 1, []
    for i in range(open_at, len(expression)):
        char = expression[i]
        if char == "'":
            quote = not quote
        elif not quote and char == "(":
            depth += 1
        elif not quote and char == ")":
            depth -= 1
            if depth == 0:
                args.append(expression[start:i].strip())
                break
        elif not quote and char == "," and depth == 1:
            args.append(expression[start:i].strip())
            start = i + 1
    return args


def test_default_cosmos_properties_are_the_baseline_expression_plus_an_empty_union_arm(
    arm: dict[str, dict[str, Any]],
) -> None:
    old = BASELINE["cosmos"]["properties"]
    new = _account(arm["cosmos"], "cosmos")["properties"]
    assert old.startswith("[union(") and new.startswith("[union(")
    # The baseline text is a strict prefix: every old byte is unchanged, one argument was added.
    assert new.startswith(old[: -len(")]")] + ", if(variables('cmkEnabled'), ")
    assert new.endswith(", createObject()))]")
    assert _top_args(new[1:-1])[:-1] == _top_args(old[1:-1])
    assert "identity" in _account(arm["cosmos"], "cosmos")
    assert _account(arm["cosmos"], "cosmos")["identity"].endswith(", null())]")


@pytest.mark.parametrize("module", ["storage", "eventhubs", "search"])
def test_default_properties_are_the_baseline_and_the_key_property_is_omitted(
    arm: dict[str, dict[str, Any]], module: str
) -> None:
    resource = _account(arm[module], module)
    new_name = NEW_PROPERTY[module]
    variables = arm[module]["variables"]
    assert (
        resource["properties"] == "[union(variables('baseProperties'), variables('cmkProperties'))]"
    )
    assert variables["baseProperties"] == BASELINE[module]["properties"]
    gated = variables["cmkProperties"]
    # One gate, an empty object on the default side, the new property only on the keyed side.
    assert "null()" not in gated
    assert f"createObject('{new_name}', " in gated
    assert resource["sku"] == BASELINE[module]["sku"]
    assert resource["apiVersion"] == BASELINE[module]["apiVersion"]
    assert gated.startswith("[if(")
    if module != "search":
        assert gated.startswith("[if(variables('cmkEnabled'), ")
        assert gated.endswith(", createObject())]")
        assert resource["identity"].startswith("[if(variables('cmkEnabled'), ")
        no_key = "createObject('type', 'None')" if module == "storage" else "null()"
        assert resource["identity"].endswith(f", {no_key})]")
    else:
        # Empty enforcement (or a refused combination) selects the first branch: {}.
        assert gated.startswith("[if(or(empty(parameters('cmkEnforcement')), ")
        assert ", createObject(), createObject('encryptionWithCmk', " in gated
        assert "identity" not in resource  # 2023-11-01 offers no user-assigned identity


def test_every_key_parameter_defaults_to_empty(arm: dict[str, dict[str, Any]]) -> None:
    for module in ("cosmos", "storage", "eventhubs"):
        params = arm[module]["parameters"]
        for name in ("cmkKeyVaultUri", "cmkKeyName", "cmkIdentityId"):
            assert params[name]["defaultValue"] == "", (module, name)
    assert arm["eventhubs"]["parameters"]["cmkKeyVersion"]["defaultValue"] == ""
    assert arm["eventhubs"]["parameters"]["skuName"]["defaultValue"] == "Standard"
    assert arm["search"]["parameters"]["cmkEnforcement"]["defaultValue"] == ""
    for name in (
        "cmkKeyVaultUri",
        "cmkIdentityId",
        "cosmosCmkKeyName",
        "storageCmkKeyName",
        "eventHubsCmkKeyName",
        "searchCmkEnforcement",
    ):
        assert arm["main"]["parameters"][name]["defaultValue"] == "", name
    assert arm["main"]["parameters"]["eventHubsSkuName"]["defaultValue"] == "Standard"


def test_keyed_output_carries_the_documented_properties(arm: dict[str, dict[str, Any]]) -> None:
    cosmos = json.dumps(_account(arm["cosmos"], "cosmos"))
    for needle in ("keyVaultKeyUri", "defaultIdentity", "UserAssignedIdentity=", "UserAssigned"):
        assert needle in cosmos, needle
    storage = _account_text(arm["storage"], "storage")
    for needle in ("Microsoft.Keyvault", "keyvaultproperties", "keyname", "keyvaulturi"):
        assert needle in storage, needle
    assert "userAssignedIdentity" in storage and "keyversion" in storage
    hubs = _account_text(arm["eventhubs"], "eventhubs")
    for needle in ("Microsoft.KeyVault", "keyVaultProperties", "keyName", "keyVaultUri"):
        assert needle in hubs, needle
    search = _account_text(arm["search"], "search")
    assert "encryptionWithCmk" in search and "enforcement" in search
    # 2023-11-01 has no service-level key property: none is emitted, no preview API is used.
    assert "serviceLevelEncryptionKey" not in search
    assert _account(arm["search"], "search")["apiVersion"] == "2023-11-01"


@pytest.mark.parametrize("module", KEYED)
def test_a_key_without_vault_or_identity_is_refused_by_a_guard(
    arm: dict[str, dict[str, Any]], module: str
) -> None:
    guard = arm[module]["variables"]["cmkGuard"]
    assert "cmk_key_requires_cmkIdentityId" in guard
    assert "cmk_key_requires_cmkKeyVaultUri" in guard
    # The guard is a lookup of a missing key in {ok: ''} and reaches the key property.
    assert arm[module]["variables"]["cmkGate"] == {"ok": ""}
    account = _account_text(arm[module], module)
    reaches_guard = "variables('cmkGuard')" in account or (
        "variables('cmkKeyUri')" in account
        and "variables('cmkGuard')" in arm[module]["variables"]["cmkKeyUri"]
    )
    assert reaches_guard


def test_event_hubs_key_needs_premium(arm: dict[str, dict[str, Any]]) -> None:
    guard = arm["eventhubs"]["variables"]["cmkGuard"]
    assert "cmk_requires_premium_sku" in guard and "'Premium'" in guard


def test_government_is_refused_for_every_service_without_a_verified_statement(
    arm: dict[str, dict[str, Any]],
) -> None:
    for module in ("storage", "eventhubs", "search"):
        guard = arm[module]["variables"]["cmkGuard"]
        assert "cmk_unverified_in_government" in guard, module
        assert "AzureUSGovernment" in guard, module
    # Cosmos has a documented Government statement: no Government refusal.
    assert "government" not in arm["cosmos"]["variables"]["cmkGuard"].lower()


def test_main_passes_the_keys_through_to_the_modules(arm: dict[str, dict[str, Any]]) -> None:
    text = json.dumps(arm["main"])
    for needle in ("cosmosCmkKeyName", "storageCmkKeyName", "eventHubsCmkKeyName"):
        assert re.search(rf"parameters\('{needle}'\)", text), needle
    assert "searchCmkEnforcement" in text and "eventHubsSkuName" in text
