"""Static render tests for the Helm 4 chart and the App Service profile (PRP-08 item 2).

Skips (with an explicit reason) when Helm 4 or the Azure CLI is not installed; a dedicated
CI job runs Helm 4.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import yaml

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "infra" / "helm"
CI_VALUES = CHART / "ci" / "values-ci.yaml"
APPSERVICE = ROOT / "infra" / "appservice"

WORKLOADS = ("api", "workers", "frontend")
AZURE_HOST = re.compile(
    r"[\w.-]+\.(?:azure\.com|azure\.us|windows\.net|microsoftonline\.com|microsoftonline\.us"
    r"|azurecr\.io|azurecr\.us|usgovcloudapi\.net|azure-api\.net)\b",
    re.IGNORECASE,
)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    # Callers pass an absolute executable from shutil.which plus a fixed argv list; no shell.
    return subprocess.run(args, capture_output=True, text=True, check=False, cwd=ROOT, timeout=120)


def _load_skip_or_fail() -> Callable[[str], NoReturn]:
    """Load the single, unit-tested ``skip_or_fail`` (tests/security/egress/ci_gate.py, #215).

    These test directories are not packages, so the helper is loaded by path instead of copied.
    """
    path = Path(__file__).resolve().parents[2] / "security" / "egress" / "ci_gate.py"
    spec = importlib.util.spec_from_file_location("_ns_ci_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.skip_or_fail  # type: ignore[no-any-return]


_skip_or_fail = _load_skip_or_fail()


def _helm() -> str:
    exe = shutil.which("helm")
    if exe is None:
        _skip_or_fail("helm is not installed; the dedicated Helm 4 CI job runs this test")
    out = _run([exe, "version", "--short"]).stdout.strip()
    match = re.match(r"v?(\d+)\.", out)
    if match is None or int(match.group(1)) != 4:
        _skip_or_fail(f"Helm 4 required (ADR-0002), found {out!r}")
    return exe


def _az() -> str:
    exe = shutil.which("az")
    if exe is None:
        _skip_or_fail("az CLI is not installed; cannot compile the App Service Bicep params")
    return exe


def _render(*extra: str) -> list[dict[str, Any]]:
    helm = _helm()
    proc = _run([helm, "template", "neurosphere", str(CHART), "-f", str(CI_VALUES), *extra])
    assert proc.returncode == 0, proc.stderr
    docs = [d for d in yaml.safe_load_all(proc.stdout) if d]
    assert docs, "helm template rendered nothing"
    return docs


def _containers(docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        d["metadata"]["labels"]["app.kubernetes.io/component"]: d["spec"]["template"]["spec"][
            "containers"
        ][0]
        for d in docs
        if d["kind"] == "Deployment"
    }


def test_three_workloads_present() -> None:
    docs = _render()
    deployments = {d["metadata"]["name"] for d in docs if d["kind"] == "Deployment"}
    services = {d["metadata"]["name"] for d in docs if d["kind"] == "Service"}
    assert deployments == {f"neurosphere-{w}" for w in WORKLOADS}
    assert services == deployments
    assert not any(d["kind"] == "Ingress" for d in docs)  # disabled by default


def test_workload_identity_and_probes() -> None:
    docs = _render()
    sa = next(d for d in docs if d["kind"] == "ServiceAccount")
    assert "azure.workload.identity/client-id" in sa["metadata"]["annotations"]
    api = _containers(docs)["api"]
    assert api["readinessProbe"]["httpGet"]["path"] == "/readyz"
    assert api["livenessProbe"]["httpGet"]["path"] == "/healthz"
    for c in _containers(docs).values():
        assert c["resources"]["requests"]
        assert c["resources"]["limits"]


def test_containers_hardened() -> None:
    docs = _render()
    for d in docs:
        if d["kind"] != "Deployment":
            continue
        pod = d["spec"]["template"]["spec"]
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        for c in pod["containers"]:
            sc = c["securityContext"]
            assert sc["runAsNonRoot"] is True
            assert sc["readOnlyRootFilesystem"] is True
            assert sc["allowPrivilegeEscalation"] is False
            assert sc["capabilities"]["drop"] == ["ALL"]


def test_no_secret_objects_or_literals() -> None:
    gated = [
        "--set",
        "secretProviderClass.enabled=true",
        "--set",
        "secretProviderClass.keyVaultName=kv-placeholder",
        "--set",
        "secretProviderClass.tenantId=00000000-0000-0000-0000-000000000000",
        "--set",
        "ingress.enabled=true",
        "--set",
        "ingress.host=app.example.invalid",
    ]
    for docs in (_render(), _render(*gated)):
        assert not any(d["kind"] == "Secret" for d in docs)
    spc = next(d for d in _render(*gated) if d["kind"] == "SecretProviderClass")
    assert spc["spec"]["provider"] == "azure"
    values_text = (CHART / "values.yaml").read_text(encoding="utf-8")
    values = yaml.safe_load(values_text)
    assert values["env"] == {}
    assert values["image"]["registry"] == ""  # nothing cloud-specific baked in


def _env(container: dict[str, Any]) -> dict[str, str]:
    return {e["name"]: e["value"] for e in container.get("env", [])}


def test_scan_opt_in_is_off_by_default_and_api_only_when_enabled() -> None:
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert values["scan"]["enabled"] is False
    for container in _containers(_render()).values():
        assert _env(container).get("NS_SCAN_ENABLED", "false") != "true"
    enabled = _containers(_render("--set", "scan.enabled=true", "--set", "scan.pageSize=500"))
    assert _env(enabled["api"])["NS_SCAN_ENABLED"] == "true"
    assert _env(enabled["api"])["NS_SCAN_PAGE_SIZE"] == "500"
    assert "NS_SCAN_MAX_PAGES" not in _env(enabled["api"])  # unset tuning keys are not rendered
    for other in ("workers", "frontend"):
        assert "NS_SCAN_ENABLED" not in _env(enabled[other])


def test_app_service_scan_opt_in_is_one_default_off_parameter() -> None:
    text = (APPSERVICE / "main.bicep").read_text(encoding="utf-8")
    assert "param scanEnabled bool = false" in text
    assert "scanEnabled ? [{ name: 'NS_SCAN_ENABLED', value: 'true' }] : []" in text


def test_deploy_apply_opt_in_is_off_by_default_and_api_only_when_enabled() -> None:
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert values["deployApply"]["enabled"] is False
    for container in _containers(_render()).values():
        assert "NS_DEPLOY_APPLY_ENABLED" not in _env(container)
    enabled = _containers(
        _render(
            "--set",
            "deployApply.enabled=true",
            "--set",
            "deployApply.registerContainer=deploy-register",
        )
    )
    assert _env(enabled["api"])["NS_DEPLOY_APPLY_ENABLED"] == "true"
    assert _env(enabled["api"])["NS_DEPLOY_APPLY_REGISTER_CONTAINER"] == "deploy-register"
    assert _env(enabled["workers"])["NS_DEPLOY_APPLY_ENABLED"] == "true"  # PRP-55 durable approvals
    assert _env(enabled["workers"])["NS_DEPLOY_APPLY_REGISTER_CONTAINER"] == "deploy-register"
    assert not [k for k in _env(enabled["frontend"]) if k.startswith("NS_DEPLOY_APPLY_")]
    bare = _containers(_render("--set", "deployApply.enabled=true"))
    assert "NS_DEPLOY_APPLY_REGISTER_CONTAINER" not in _env(bare["api"])  # unset is not rendered


def test_app_service_deploy_apply_opt_in_is_one_default_off_parameter() -> None:
    text = (APPSERVICE / "main.bicep").read_text(encoding="utf-8")
    assert "param deployApplyEnabled bool = false" in text
    expected = "deployApplyEnabled ? [{ name: 'NS_DEPLOY_APPLY_ENABLED', value: 'true' }] : []"
    assert expected in text
    assert text.count("deployApplySettings,") == 2  # api and workers sites, never the frontend


def test_evaluation_env_reaches_workers_and_api_pilot_ids() -> None:
    """PRP-16 item 12: the workers run the evaluation role from the image's synthetic registry."""
    # The chart keeps workers idle by default (no NS_WORKER_ROLES); roles are opted into.
    assert "NS_WORKER_ROLES" not in _env(_containers(_render())["workers"])
    roles = "ingestion\\,projections\\,aggregates\\,actions\\,hitl_timers\\,lifecycle\\,evaluation"
    default = _containers(_render("--set", f"workers.roles={roles}"))
    workers = _env(default["workers"])
    assert "evaluation" in workers["NS_WORKER_ROLES"].split(",")
    assert workers["NS_WORKER_EVAL_DATA_DIR"] == "/app/evaluation-data"
    assert workers["NS_WORKER_EVAL_JUDGE"] == "fixture"
    # Pilot domain/subject empty by default: the offline stage stays idle (nothing invented).
    assert not [k for k in workers if k.startswith("NS_WORKER_EVAL_PILOT_")]
    assert _env(default["api"])["NS_EVALUATION_PILOT_DATASET_IDS"] == "sbx-groundedness-pilot"
    assert "NS_EVALUATION_PILOT_DATASET_IDS" not in _env(default["frontend"])
    piloted = _containers(
        _render(
            "--set",
            "evaluation.pilotDomainId=commercial:acme:sandbox:domain:dom-001",
            "--set",
            "evaluation.pilotSubjectId=commercial:acme:sandbox:agent:a-000000",
        )
    )
    env = _env(piloted["workers"])
    assert env["NS_WORKER_EVAL_PILOT_DOMAIN_ID"] == "commercial:acme:sandbox:domain:dom-001"
    assert env["NS_WORKER_EVAL_PILOT_SUBJECT_ID"] == "commercial:acme:sandbox:agent:a-000000"
    assert env["NS_WORKER_EVAL_PILOT_DATASET_IDS"] == "sbx-groundedness-pilot"


def test_search_provider_is_set_on_the_api_container_only() -> None:
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert values["search"]["provider"] == "fixture"
    default = _containers(_render())
    assert _env(default["api"])["NS_SEARCH_PROVIDER"] == "fixture"
    assert "NS_SEARCH_SERVICE" not in _env(default["api"])  # unset names are not rendered
    azure = _containers(
        _render(
            "--set",
            "search.provider=azure",
            "--set",
            "search.service=ns-search",
            "--set",
            "search.region=eastus",
        )
    )
    env = _env(azure["api"])
    assert (env["NS_SEARCH_PROVIDER"], env["NS_SEARCH_SERVICE"], env["NS_SEARCH_REGION"]) == (
        "azure",
        "ns-search",
        "eastus",
    )
    for other in ("workers", "frontend"):
        assert not [k for k in _env(azure[other]) if k.startswith("NS_SEARCH_")]
    unset = _containers(_render("--set", "search.provider="))
    assert "NS_SEARCH_PROVIDER" not in _env(unset["api"])


def test_copilot_settings_are_set_on_the_api_container_only() -> None:
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert values["copilot"]["mode"] == "disabled"
    default = _containers(_render())
    assert {k: v for k, v in _env(default["api"]).items() if k.startswith("NS_COPILOT_")} == {
        "NS_COPILOT_MODE": "disabled"
    }
    expected = {
        "mode": ("NS_COPILOT_MODE", "approved_endpoint"),
        "endpoint": ("NS_COPILOT_ENDPOINT", "https://loom.example.invalid"),
        "deployment": ("NS_COPILOT_DEPLOYMENT", "gpt-mini"),
        "apiVersion": ("NS_COPILOT_API_VERSION", "2025-01-01"),
        "region": ("NS_COPILOT_REGION", "eastus"),
        "modelFeature": ("NS_COPILOT_MODEL_FEATURE", "chat"),
        "sku": ("NS_COPILOT_SKU", "GlobalStandard"),
        "oauthScope": ("NS_COPILOT_OAUTH_SCOPE", "https://cognitiveservices.azure.com/.default"),
        "docsDir": ("NS_COPILOT_DOCS_DIR", "/app/docs-site"),
        "docsBaseUrl": ("NS_COPILOT_DOCS_BASE_URL", "https://docs.example.invalid/"),
    }
    args: list[str] = []
    for key, (_, value) in expected.items():
        args += ["--set", f"copilot.{key}={value}"]
    full = _containers(_render(*args))
    env = _env(full["api"])
    for name, value in expected.values():
        assert env[name] == value
    copilot_names = [k for k in env if k.startswith("NS_COPILOT_")]
    assert sorted(copilot_names) == sorted(name for name, _ in expected.values())
    assert not [n for n in copilot_names if re.search(r"KEY|SECRET|PASSWORD", n)]
    for other in ("workers", "frontend"):
        assert not [k for k in _env(full[other]) if k.startswith("NS_COPILOT_")]


def test_bicep_sets_the_search_provider_on_the_api_site_only() -> None:
    text = (APPSERVICE / "main.bicep").read_text(encoding="utf-8")
    assert "param searchProvider string = 'fixture'" in text
    assert "{ name: 'NS_SEARCH_PROVIDER', value: searchProvider }" in text
    assert text.count("searchSettings,") == 1  # the api site only
    demo = (ROOT / "infra" / "demo" / "main.bicep").read_text(encoding="utf-8")
    assert "param searchProvider string = 'fixture'" in demo
    assert demo.count("searchProvider: searchProvider") == 2  # bootstrap and final pass


def test_registry_is_required() -> None:
    helm = _helm()
    client = "serviceAccount.workloadIdentity.clientId=00000000-0000-0000-0000-000000000000"
    proc = _run(
        [
            helm,
            "template",
            "neurosphere",
            str(CHART),
            "--set",
            client,
            "--set",
            "env.NS_CLOUD=commercial",
        ]
    )
    assert proc.returncode != 0
    assert "image.registry is required" in proc.stderr


def test_images_match_app_service_profile() -> None:
    images = {n: c["image"] for n, c in _containers(_render()).items()}

    az = _az()
    proc = _run(
        [az, "bicep", "build-params", "--file", str(APPSERVICE / "main.bicepparam"), "--stdout"]
    )
    assert proc.returncode == 0, proc.stderr
    built = json.loads(proc.stdout)
    given = json.loads(built["parametersJson"])["parameters"]
    template = json.loads(built["templateJson"])["parameters"]
    resolved = {
        k: given[k]["value"] if k in given else template[k].get("defaultValue")
        for k in ("imageRegistry", "imageTag", "apiRepository", "workersRepository")
    }
    for name, repo_key in (("api", "apiRepository"), ("workers", "workersRepository")):
        expected = f"{resolved['imageRegistry']}/{resolved[repo_key]}:{resolved['imageTag']}"
        assert images[name] == expected


def test_app_service_security_posture() -> None:
    text = (APPSERVICE / "main.bicep").read_text(encoding="utf-8")
    sites = len(re.findall(r"^resource \w+ 'Microsoft\.Web/sites@", text, re.MULTILINE))
    assert sites >= 2
    assert text.count("httpsOnly: true") == sites
    assert text.count("minTlsVersion: '1.2'") == sites
    assert text.count("ftpsState: 'Disabled'") == sites
    assert "@Microsoft.KeyVault(SecretUri=" in text
    assert re.search(r"(?i)(password|accountkey|connectionstring)\s*[:=]\s*'", text) is None


def test_no_literal_azure_endpoints() -> None:
    # values-government.yaml (PRP-20) is the one cloud-specific values file: it must name
    # Government hosts, and tests/unit/government_profile proves it names nothing else.
    files = [
        *(f for f in CHART.rglob("*.yaml") if f.name != "values-government.yaml"),
        *CHART.rglob("*.tpl"),
        APPSERVICE / "main.bicep",
        APPSERVICE / "main.bicepparam",
    ]
    for f in files:
        assert AZURE_HOST.search(f.read_text(encoding="utf-8")) is None, f
    helm = _helm()
    rendered = _run([helm, "template", "neurosphere", str(CHART), "-f", str(CI_VALUES)]).stdout
    assert AZURE_HOST.search(rendered) is None


def test_extension_points_left_to_later_prps() -> None:
    assert (CHART / "values-government.yaml").exists()  # PRP-20 shipped the Government values
    # PRP-12 shipped the NetworkPolicy template; it is on by default.
    assert (CHART / "templates" / "networkpolicy.yaml").exists()
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert values["networkPolicy"]["enabled"] is True


def test_chart_requires_ns_cloud() -> None:
    """PRP-52: no NS_CLOUD means no render; a value outside the allowed set fails too."""
    helm = _helm()
    base = [helm, "template", "neurosphere", str(CHART)]
    client = "serviceAccount.workloadIdentity.clientId=00000000-0000-0000-0000-000000000000"
    no_cloud = _run([*base, "--set", "image.registry=registry.example.invalid", "--set", client])
    assert no_cloud.returncode != 0
    assert "env.NS_CLOUD is required" in no_cloud.stderr
    bad = _run([*base, "-f", str(CI_VALUES), "--set", "env.NS_CLOUD=moon"])
    assert bad.returncode != 0
    assert "commercial or government" in bad.stderr
    for cloud in ("commercial", "government"):
        ok = _run([*base, "-f", str(CI_VALUES), "--set", f"env.NS_CLOUD={cloud}"])
        assert ok.returncode == 0, ok.stderr
