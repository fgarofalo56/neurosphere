"""PRP-84 item 7b: App Service autoscale is opt-in in both templates (compiled ARM is inspected).

``az bicep build`` output is walked, descending into the nested module deployments, so the demo
template's embedded App Service template is checked too. Skips when ``az`` is missing.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
AUTOSCALE = "Microsoft.Insights/autoscalesettings"
AZ = shutil.which("az")
requires_az = pytest.mark.skipif(
    AZ is None, reason="az CLI not on PATH; the CI bicep job is the backstop for these builds"
)


def _compile(relative: str) -> dict[str, Any]:
    assert AZ is not None
    proc = subprocess.run(
        [AZ, "bicep", "build", "--file", str(ROOT / relative), "--stdout"],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, f"az bicep build {relative} failed:\n{proc.stderr}"
    return json.loads(proc.stdout)  # type: ignore[no-any-return]


def _resources(template: dict[str, Any]) -> list[dict[str, Any]]:
    res = template.get("resources", [])
    return list(res.values()) if isinstance(res, dict) else list(res)


def _walk(template: dict[str, Any]) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """(resource, owning template) for every resource, including nested deployments."""
    for res in _resources(template):
        yield res, template
        props = res.get("properties")
        nested = props.get("template") if isinstance(props, dict) else None
        if isinstance(nested, dict):
            yield from _walk(nested)


def _autoscale(template: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(r, t) for r, t in _walk(template) if r.get("type") == AUTOSCALE]


@requires_az
@pytest.mark.parametrize(
    ("path", "param"),
    [
        ("infra/appservice/main.bicep", "enableAutoscale"),
        ("infra/demo/main.bicep", "enableAppServiceAutoscale"),
    ],
)
def test_autoscale_is_conditional_and_defaults_off(path: str, param: str) -> None:
    template = _compile(path)
    assert template["parameters"][param]["type"] == "bool"
    assert template["parameters"][param]["defaultValue"] is False
    found = _autoscale(template)
    assert found, "the autoscale resource is not emitted at all (expected a conditional one)"
    for res, owner in found:
        condition = res.get("condition")
        assert isinstance(condition, str), "autoscale resource has no condition: always emitted"
        assert "enableAutoscale" in condition
        assert owner["parameters"]["enableAutoscale"]["defaultValue"] is False
    # Nothing at the top level of the demo template is an unconditional autoscale resource.
    assert all(r.get("condition") for r in _resources(template) if r.get("type") == AUTOSCALE)


@requires_az
def test_demo_passes_the_switch_only_to_the_final_site_pass() -> None:
    template = _compile("infra/demo/main.bicep")
    passes = {
        r["name"]: r
        for r in _resources(template)
        if r.get("type") == "Microsoft.Resources/deployments" and "appservice" in str(r["name"])
    }
    assert len(passes) == 2
    with_switch = [
        n for n, r in passes.items() if "enableAutoscale" in r["properties"].get("parameters", {})
    ]
    assert len(with_switch) == 1 and "bootstrap" not in with_switch[0]
    params = passes[with_switch[0]]["properties"]["parameters"]
    assert "enableAppServiceAutoscale" in json.dumps(params["enableAutoscale"])


@requires_az
def test_autoscale_resource_shape() -> None:
    template = _compile("infra/appservice/main.bicep")
    ((res, _),) = _autoscale(template)
    assert res["apiVersion"] == "2022-10-01"
    props = res["properties"]
    assert props["enabled"] is True
    assert "serverfarms" in props["targetResourceUri"] and "plan" in props["targetResourceUri"]
    (profile,) = props["profiles"]
    assert set(profile["capacity"]) == {"minimum", "maximum", "default"}
    directions = {}
    for rule in profile["rules"]:
        trigger, action = rule["metricTrigger"], rule["scaleAction"]
        assert trigger["metricName"] == "CpuPercentage"
        assert trigger["timeGrain"] == "PT1M" and trigger["timeWindow"] == "PT5M"
        assert action["type"] == "ChangeCount" and action["value"] == "1"
        directions[action["direction"]] = trigger["operator"]
    assert directions == {"Increase": "GreaterThan", "Decrease": "LessThan"}


def test_autoscale_defaults_in_bicepparam_are_off() -> None:
    text = (ROOT / "infra" / "demo" / "main.bicepparam").read_text(encoding="utf-8")
    assert "param enableAppServiceAutoscale = false" in text


def _plan_and_workers(template: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = next(r for r in _resources(template) if r["type"] == "Microsoft.Web/serverfarms")
    workers = next(
        r
        for r in _resources(template)
        if r["type"] == "Microsoft.Web/sites"
        and str(r["name"]).endswith("-workers', parameters('namePrefix'))]")
    )
    return plan, workers


@requires_az
def test_workers_are_pinned_to_one_instance_when_autoscale_is_on() -> None:
    template = _compile("infra/appservice/main.bicep")
    plan, workers = _plan_and_workers(template)
    # Both are conditional on the switch only: the expression is if(switch, value, null()), so
    # with the switch off the property is omitted and the default build is unchanged.
    assert plan["properties"]["perSiteScaling"] == (
        "[if(parameters('enableAutoscale'), true(), null())]"
    )
    assert workers["properties"]["siteConfig"]["numberOfWorkers"] == (
        "[if(parameters('enableAutoscale'), 1, null())]"
    )
    # The api and frontend are capped at the autoscale maximum (per-site scaling) so they can grow;
    # null with the switch off keeps the default build unchanged.
    expected = "[if(parameters('enableAutoscale'), parameters('autoscaleMaxInstances'), null())]"
    for suffix in ("-api", "-web"):
        site = next(
            r
            for r in _resources(template)
            if r["type"] == "Microsoft.Web/sites"
            and str(r["name"]).endswith(f"{suffix}', parameters('namePrefix'))]")
        )
        assert site["properties"]["siteConfig"]["numberOfWorkers"] == expected, suffix
