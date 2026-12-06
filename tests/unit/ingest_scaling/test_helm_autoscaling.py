"""PRP-84 item 3: Helm autoscaling, PodDisruptionBudgets and worker pools (render tests).

Skips (with an explicit reason) when Helm 4 is not installed; the dedicated Helm CI job runs it.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "infra" / "helm"
CI_VALUES = CHART / "ci" / "values-ci.yaml"
AUTOSCALE_VALUES = CHART / "ci" / "values-autoscale.yaml"
GOV_VALUES = CHART / "values-government.yaml"


def _load_skip_or_fail() -> Callable[[str], NoReturn]:
    path = Path(__file__).resolve().parents[2] / "security" / "egress" / "ci_gate.py"
    spec = importlib.util.spec_from_file_location("_ns_ci_gate_scaling", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.skip_or_fail  # type: ignore[no-any-return]


_skip_or_fail = _load_skip_or_fail()


def _helm() -> str:
    exe = shutil.which("helm")
    if exe is None:
        _skip_or_fail("helm is not installed; the dedicated Helm 4 CI job runs this test")
    out = subprocess.run(
        [exe, "version", "--short"], capture_output=True, text=True, check=False, timeout=60
    ).stdout.strip()
    match = re.match(r"v?(\d+)\.", out)
    if match is None or int(match.group(1)) != 4:
        _skip_or_fail(f"Helm 4 required (ADR-0002), found {out!r}")
    return exe


def _template(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_helm(), "template", "neurosphere", str(CHART), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=120,
    )


def _render(*args: str) -> list[dict[str, Any]]:
    proc = _template(*args)
    assert proc.returncode == 0, proc.stderr
    return [d for d in yaml.safe_load_all(proc.stdout) if d]


def _kinds(docs: list[dict[str, Any]], kind: str) -> dict[str, dict[str, Any]]:
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == kind}


def test_default_render_is_unchanged_and_has_no_scaling_objects() -> None:
    docs = _render("-f", str(CI_VALUES))
    deployments = _kinds(docs, "Deployment")
    assert set(deployments) == {"neurosphere-api", "neurosphere-workers", "neurosphere-frontend"}
    for kind in (
        "HorizontalPodAutoscaler",
        "ScaledObject",
        "TriggerAuthentication",
        "PodDisruptionBudget",
    ):
        assert not _kinds(docs, kind), kind
    replicas = {n: d["spec"]["replicas"] for n, d in deployments.items()}
    assert replicas == {"neurosphere-api": 2, "neurosphere-workers": 1, "neurosphere-frontend": 2}
    workers = deployments["neurosphere-workers"]
    assert workers["spec"]["selector"]["matchLabels"] == {
        "app.kubernetes.io/instance": "neurosphere",
        "app.kubernetes.io/component": "workers",
    }
    assert "neurosphere.io/worker-pool" not in workers["metadata"]["labels"]
    explicit = _render("-f", str(CI_VALUES), "--set", "workers.pools=null")
    assert explicit == docs


def test_values_default_scaling_is_off() -> None:
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert values["autoscaling"]["enabled"] is False
    assert values["podDisruptionBudget"]["enabled"] is False
    assert values["workers"]["pools"] == []
    assert values["eventHubs"]["partitions"] == 4
    assert values["api"]["resources"]["limits"]["cpu"] == "1"  # the CPU note is comment-only


def test_autoscale_render_emits_hpa_keda_and_pdbs() -> None:
    docs = _render("-f", str(AUTOSCALE_VALUES))
    hpa = _kinds(docs, "HorizontalPodAutoscaler")["neurosphere-api"]["spec"]
    assert hpa["scaleTargetRef"]["name"] == "neurosphere-api"
    assert (hpa["minReplicas"], hpa["maxReplicas"]) == (2, 6)
    cpu = hpa["metrics"][0]["resource"]
    assert cpu["name"] == "cpu" and cpu["target"]["averageUtilization"] == 70

    scaled = _kinds(docs, "ScaledObject")["neurosphere-workers-ingest"]["spec"]
    assert scaled["scaleTargetRef"]["name"] == "neurosphere-workers-ingest"
    assert (scaled["minReplicaCount"], scaled["maxReplicaCount"]) == (1, 4)
    trigger = scaled["triggers"][0]
    assert trigger["type"] == "azure-eventhub"
    meta = trigger["metadata"]
    assert meta["checkpointStrategy"] == "blobMetadata"
    assert meta["blobContainer"] == "ns-ingestion-checkpoints"
    assert meta["eventHubName"] == "telemetry"
    assert meta["consumerGroup"] == "normalizer"
    assert meta["unprocessedEventThreshold"] == "64"
    assert meta["cloud"] == "AzurePublicCloud"
    assert "connection" not in " ".join(meta).lower()  # workload identity, no connection string
    auth = _kinds(docs, "TriggerAuthentication")
    assert trigger["authenticationRef"]["name"] in auth
    pod_identity = auth[trigger["authenticationRef"]["name"]]["spec"]["podIdentity"]
    assert pod_identity["provider"] == "azure-workload"

    pdbs = _kinds(docs, "PodDisruptionBudget")
    assert set(pdbs) == {
        "neurosphere-api",
        "neurosphere-workers-ingest",
        "neurosphere-workers-singletons",
    }

    deployments = _kinds(docs, "Deployment")
    assert "replicas" not in deployments["neurosphere-api"]["spec"]  # the HPA owns it
    assert "replicas" not in deployments["neurosphere-workers-ingest"]["spec"]  # KEDA owns it
    assert deployments["neurosphere-workers-singletons"]["spec"]["replicas"] == 1
    assert "neurosphere-workers" not in deployments  # pools replace the single Deployment


def test_pool_roles_and_selectors() -> None:
    deployments = _kinds(_render("-f", str(AUTOSCALE_VALUES)), "Deployment")
    env = {
        n: {e["name"]: e["value"] for e in d["spec"]["template"]["spec"]["containers"][0]["env"]}
        for n, d in deployments.items()
    }
    assert env["neurosphere-workers-ingest"]["NS_WORKER_ROLES"] == "ingestion"
    singles = env["neurosphere-workers-singletons"]["NS_WORKER_ROLES"].split(",")
    assert "ingestion" not in singles
    assert {"projections", "aggregates", "actions", "hitl_timers", "lifecycle"} <= set(singles)
    selectors = {
        n: d["spec"]["selector"]["matchLabels"] for n, d in deployments.items() if "workers" in n
    }
    pools = {s["neurosphere.io/worker-pool"] for s in selectors.values()}
    assert pools == {"ingest", "singletons"}  # selectors never overlap
    for d in deployments.values():
        labels = d["spec"]["template"]["metadata"]["labels"]
        assert labels["app.kubernetes.io/component"] in {"api", "workers", "frontend"}


@pytest.mark.parametrize("partitions,expected", [("2", 2), ("8", 4)])
def test_ingestion_max_replicas_is_capped_by_partitions(partitions: str, expected: int) -> None:
    docs = _render("-f", str(AUTOSCALE_VALUES), "--set", f"eventHubs.partitions={partitions}")
    scaled = _kinds(docs, "ScaledObject")["neurosphere-workers-ingest"]["spec"]
    assert scaled["maxReplicaCount"] == expected  # min(maxReplicas 4, partitions)


def test_government_values_select_the_gov_keda_cloud() -> None:
    docs = _render(
        "-f",
        str(AUTOSCALE_VALUES),
        "-f",
        str(GOV_VALUES),
        "--set",
        "image.registry=registry.example.invalid",
    )
    scaled = _kinds(docs, "ScaledObject")["neurosphere-workers-ingest"]["spec"]
    assert scaled["triggers"][0]["metadata"]["cloud"] == "AzureUSGovernmentCloud"


def test_single_instance_role_in_a_scalable_pool_fails() -> None:
    # Replicas above one.
    proc = _template("-f", str(AUTOSCALE_VALUES), "--set", "workers.pools[1].replicas=2")
    assert proc.returncode != 0
    assert 'role "projections" must run as a single instance' in proc.stderr
    assert "cannot be in a scalable pool" in proc.stderr
    # Inside the autoscaled ingestion pool.
    proc = _template(
        "-f", str(AUTOSCALE_VALUES), "--set", "workers.pools[0].roles={ingestion,actions}"
    )
    assert proc.returncode != 0
    assert 'role "actions" must run as a single instance' in proc.stderr
    assert "autoscaled" in proc.stderr


def test_pool_validation_messages() -> None:
    dup = _template(
        "-f", str(AUTOSCALE_VALUES), "--set", "workers.pools[1].roles={projections,ingestion}"
    )
    assert dup.returncode != 0
    assert "must run in exactly one pool" in dup.stderr
    unknown = _template("-f", str(AUTOSCALE_VALUES), "--set", "workers.pools[1].roles={bogus}")
    assert unknown.returncode != 0
    assert 'unknown role "bogus"' in unknown.stderr
    no_pools = _template(
        "-f", str(CI_VALUES), "--set", "autoscaling.enabled=true", "--set", "workers.pools=null"
    )
    assert no_pools.returncode != 0
    assert "requires workers.pools" in no_pools.stderr


def test_keda_requires_names_when_enabled() -> None:
    proc = _template(
        "-f",
        str(AUTOSCALE_VALUES),
        "--set",
        "autoscaling.workers.ingestion.storageAccountName=",
    )
    assert proc.returncode != 0
    assert "storageAccountName is required" in proc.stderr
