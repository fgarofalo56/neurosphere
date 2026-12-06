"""PRP-84 item 7: every command in docs/runbooks/ingest-scaling.md parses offline, no real ids.

Only fenced shell blocks hold commands. Each line is checked against the real tool:

* ``run_ingest_e2e.py`` lines run the real CLI with ``--dry-run`` (prints the plan, no network);
* ``helm template`` lines render the chart; ``helm upgrade`` lines are rendered as ``helm template``
  with the CI values (the same ``--set`` arguments, no cluster);
* ``docker compose`` lines run ``config --quiet`` on the same files and profile;
* ``export`` lines may only set the four documented secret variables, to ``<placeholder>`` values.

Helm and docker are skipped when missing (a failure under CI, by the repo's rule).
"""

from __future__ import annotations

import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import pytest

ROOT = Path(__file__).resolve().parents[3]
RUNBOOK = ROOT / "docs" / "runbooks" / "ingest-scaling.md"
RUNNER = ROOT / "tests" / "load" / "ingest_e2e" / "run_ingest_e2e.py"
CI_VALUES = "infra/helm/ci/values-ci.yaml"
AUTOSCALE_VALUES = "infra/helm/ci/values-autoscale.yaml"

FENCE = re.compile(r"^```bash\n(.*?)^```", re.DOTALL | re.MULTILINE)
GUID = re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
SUBSCRIPTION = re.compile(r"/subscriptions/", re.IGNORECASE)
URL = re.compile(r"https?://([^\s/\"'`)>,]+)")
CLOUD_HOST = re.compile(
    r"\.(azure[a-z-]*|windows|microsoftonline|usgovcloudapi|azurewebsites)\.(com|net|us)\b",
    re.IGNORECASE,
)
PLACEHOLDER = re.compile(r"<[a-z][a-z0-9-]*>")
ENV_PREFIX = re.compile(r"^[A-Z][A-Z0-9_]*=")
SECRET_ENV = {
    "NS_LOAD_CREDENTIALS_JSON",
    "NS_E2E_PROBE_PRODUCER_ID",
    "NS_E2E_PROBE_PRODUCER_SECRET",
    "NS_E2E_READER_TOKEN",
    "NS_E2E_ADMIN_TOKEN",
}


def _skip_or_fail(reason: str) -> NoReturn:
    path = Path(__file__).resolve().parents[2] / "security" / "egress" / "ci_gate.py"
    spec = importlib.util.spec_from_file_location("_ns_ci_gate_runbook", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    skip: Callable[[str], NoReturn] = module.skip_or_fail
    skip(reason)


def _text() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


def _lines() -> list[str]:
    out: list[str] = []
    for block in FENCE.findall(_text()):
        for raw in block.splitlines():
            line = raw.strip()
            if line and not line.startswith("#"):
                out.append(line)
    return out


def _fill(token: str) -> str:
    """Placeholders become harmless literal values (hosts keep a reserved TLD)."""
    token = token.replace("https://<edge-host>", "https://edge.example.invalid")
    return PLACEHOLDER.sub("placeholder", token)


def _split(line: str) -> tuple[dict[str, str], list[str]]:
    tokens = shlex.split(line)
    env: dict[str, str] = {}
    while tokens and ENV_PREFIX.match(tokens[0]):
        name, _, value = tokens.pop(0).partition("=")
        env[name] = value
    return env, [_fill(t) for t in tokens]


def _by_tool(tool: str) -> list[tuple[dict[str, str], list[str]]]:
    out = []
    for line in _lines():
        env, tokens = _split(line)
        if tokens and tokens[0] == tool:
            out.append((env, tokens))
    return out


def _runner_lines() -> list[tuple[dict[str, str], list[str]]]:
    return [
        (env, tokens)
        for env, tokens in (_split(line) for line in _lines())
        if any(t.endswith("run_ingest_e2e.py") for t in tokens)
    ]


def test_every_fenced_line_is_a_known_tool() -> None:
    known = {"docker", "helm", "uv", "export", "az"}
    lines = _lines()
    assert lines, "no fenced shell commands found"
    for line in lines:
        _, tokens = _split(line)
        assert tokens[0] in known, f"unclassified command (not verified by any test): {line}"


def test_exports_are_the_documented_secret_variables_with_placeholders() -> None:
    seen = set()
    for line in _lines():
        tokens = shlex.split(line)
        if tokens[0] != "export":
            continue
        assert len(tokens) == 2, line
        name, _, value = tokens[1].partition("=")
        assert name in SECRET_ENV, f"unexpected export {name}"
        assert PLACEHOLDER.fullmatch(value), f"{name} must be a <placeholder>, got {value!r}"
        seen.add(name)
    assert seen == SECRET_ENV


PROBE = ROOT / "tests" / "load" / "ingest_e2e" / "provision_probe_producer.py"
PARSE_SNIPPET = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from ingest_e2e.provision_probe_producer import build_parser; "
    "build_parser().parse_args(sys.argv[2:])"
)


def _probe_lines() -> list[tuple[dict[str, str], list[str]]]:
    return [
        (env, tokens)
        for env, tokens in (_split(line) for line in _lines())
        if any(t.endswith("provision_probe_producer.py") for t in tokens)
    ]


@pytest.mark.parametrize("env,tokens", _probe_lines(), ids=lambda v: str(v)[-50:])
def test_probe_provisioner_line_parses_offline(env: dict[str, str], tokens: list[str]) -> None:
    index = next(i for i, t in enumerate(tokens) if t.endswith("provision_probe_producer.py"))
    assert (ROOT / tokens[index]).is_file()
    args = tokens[index + 1 :]
    assert "--env-file" in args
    env_file = Path(args[args.index("--env-file") + 1])
    assert env_file.parts[0] == "temp", "the probe env file must be under temp/"
    proc = subprocess.run(
        [sys.executable, "-c", PARSE_SNIPPET, str(ROOT / "tests" / "load"), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=120,
    )
    assert proc.returncode == 0, f"{args}: {proc.stderr}"


def test_probe_provisioner_is_documented_with_a_loopback_host() -> None:
    lines = _probe_lines()
    assert len(lines) == 1
    _, tokens = lines[0]
    assert tokens[tokens.index("--host") + 1] == "http://127.0.0.1:8000"


AZ_ALLOWED_FLAGS = {"--tenant", "--scope", "--query", "-o"}


def test_az_token_lines_are_allowed_and_never_executed() -> None:
    lines = [tokens for _, tokens in (_split(line) for line in _lines()) if tokens[0] == "az"]
    assert len(lines) == 1, "expected exactly one az command (the reader token)"
    tokens = lines[0]
    assert tokens[:3] == ["az", "account", "get-access-token"], tokens
    flags = {t for t in tokens[3:] if t.startswith("-") and t != ">"}
    assert flags <= AZ_ALLOWED_FLAGS, flags
    assert tokens[tokens.index(">") + 1].startswith("temp/"), "the token goes to a file under temp/"
    assert tokens[tokens.index("--scope") + 1].endswith("/.default")


def test_a_baseline_matched_local_run_is_documented() -> None:
    matched = [
        tokens
        for _, tokens in _runner_lines()
        if "--no-ramp" in tokens and "http://127.0.0.1:8000" in tokens
    ]
    assert len(matched) == 1
    tokens = matched[0]
    assert tokens[tokens.index("--users") + 1] == "20"
    assert tokens[tokens.index("--spawn-rate") + 1] == "20"
    assert "--out-suffix" in tokens


def test_runner_lines_cover_every_profile() -> None:
    profiles = set()
    for _, tokens in _runner_lines():
        profiles.add(next(t for t in tokens if t in {"pilot-1k", "enterprise-10k", "capture-on"}))
    assert profiles == {"pilot-1k", "enterprise-10k", "capture-on"}


@pytest.mark.parametrize("env,tokens", _runner_lines(), ids=lambda v: str(v)[-50:])
def test_runner_command_parses_with_dry_run(env: dict[str, str], tokens: list[str]) -> None:
    index = next(i for i, t in enumerate(tokens) if t.endswith("run_ingest_e2e.py"))
    args = [t for t in tokens[index + 1 :] if t != "--dry-run"]
    assert (ROOT / tokens[index]).is_file()
    child_env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("NS_E2E_") and k not in {"NS_LIVE_APPROVED", "NS_LOAD_CREDENTIALS_JSON"}
    }
    child_env.update(env)
    proc = subprocess.run(
        [sys.executable, str(RUNNER), *args, "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        env=child_env,
        timeout=120,
    )
    assert proc.returncode == 0, f"{args}: {proc.stderr}"
    assert proc.stdout.strip().startswith("{"), proc.stdout[:200]


def test_real_azure_runs_need_the_approval_variable() -> None:
    non_loopback = [
        (env, tokens)
        for env, tokens in _runner_lines()
        if any(t.startswith("https://") for t in tokens)
    ]
    assert len(non_loopback) == 3
    for env, tokens in non_loopback:
        assert env.get("NS_LIVE_APPROVED") == "1"
        assert "--environment-label" in tokens


def _helm_exe() -> str:
    exe = shutil.which("helm")
    if exe is None:
        _skip_or_fail("helm is not installed; the dedicated Helm 4 CI job runs this test")
    return exe


def _helm_argv(tokens: list[str]) -> list[str]:
    sub = tokens[1]
    if sub == "template":
        return tokens[2:]
    assert sub == "upgrade", f"unsupported helm subcommand {sub}"
    release, chart, *rest = tokens[2:]
    argv = [release, chart, "-f", CI_VALUES]
    skip_next = False
    for tok in rest:
        if skip_next:
            skip_next = False
            continue
        if tok in {"--reuse-values", "--install", "--wait"}:
            continue
        if tok in {"-f", "--values"}:
            skip_next = True  # operator values files do not exist offline; the CI values stand in
            continue
        argv.append(tok)
    return argv


def tokens_text(tokens: list[str]) -> str:
    return " ".join(tokens)


@pytest.mark.parametrize("env,tokens", _by_tool("helm"), ids=lambda v: str(v)[-50:])
def test_helm_command_renders(env: dict[str, str], tokens: list[str]) -> None:
    exe = _helm_exe()
    argv = _helm_argv(tokens)
    proc = subprocess.run(
        [exe, "template", *argv],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=180,
    )
    assert proc.returncode == 0, f"{tokens}: {proc.stderr}"


def test_helm_lines_include_autoscale_fixture_and_rollback() -> None:
    joined = [tokens_text(t) for _, t in _by_tool("helm")]
    assert any(AUTOSCALE_VALUES in j for j in joined)
    assert any("autoscaling.enabled=false" in j for j in joined)
    assert any("workers.pools=[]" in j for j in joined)


def _compose_argv(tokens: list[str]) -> list[str]:
    assert tokens[:2] == ["docker", "compose"]
    cut = tokens.index("up")
    head = tokens[:cut]
    for tok in head:
        if tok.endswith((".yml", ".yaml")):
            assert (ROOT / tok).is_file(), f"missing compose file {tok}"
    return [*head, "config", "--quiet"]


@pytest.mark.parametrize("env,tokens", _by_tool("docker"), ids=lambda v: str(v)[-50:])
def test_compose_command_parses(env: dict[str, str], tokens: list[str]) -> None:
    exe = shutil.which("docker")
    if exe is None:
        _skip_or_fail("docker is not installed")
    argv = _compose_argv(tokens)
    proc = subprocess.run(
        [exe, *argv[1:]],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        env={**os.environ, **env},
        timeout=180,
    )
    assert proc.returncode == 0, f"{tokens}: {proc.stderr}"


def test_compose_lines_use_the_multiworker_override_and_a_rollback() -> None:
    joined = [tokens_text(t) for _, t in _by_tool("docker")]
    assert any("compose.multiworker.yml" in j for j in joined)
    assert any("NS_API_WEB_CONCURRENCY" in tokens_text(shlex.split(line)) for line in _lines())
    assert any("compose.multiworker.yml" not in j for j in joined)


def test_documents_the_required_topics() -> None:
    text = _text()
    for needle in (
        "WEB_CONCURRENCY",
        "NS_INGEST_MAX_IN_FLIGHT",
        "ingest_overloaded",
        "Retry-After",
        "NS_INGEST_PUBLISH_CONCURRENCY",
        "workers.pools",
        "autoscaling.enabled",
        "lagThreshold",
        "podDisruptionBudget.enabled",
        "api.resources.limits.cpu",
        "azure-workload",
        "Azure Event Hubs Data Receiver",
        "Storage Blob Data Reader",
        "identityId",
        "NS_LIVE_APPROVED=1",
        "--environment-label",
        "NS_LOAD_CREDENTIALS_JSON",
        "NS_E2E_PROBE_PRODUCER_ID",
        "NS_E2E_PROBE_PRODUCER_SECRET",
        "NS_E2E_READER_TOKEN",
        "PRP-66",
        "NS_E2E_ADMIN_TOKEN",
        "provision_probe_producer.py",
        "--no-ramp",
        "--out-suffix",
        "--spawn-rate",
        "perSiteScaling",
        "numberOfWorkers",
        "issue 494",
        "<release>-workers",
        "spend row",
        "VPN",
        "docs/evidence/G07/ingest",
        "Roll back",
    ):
        assert needle in text, f"runbook does not mention {needle!r}"
    assert "NOT run" in text and "OPEN" in text
    # Only ingestion is described as scalable.
    assert "Only the `ingestion` role may run at more than one replica" in text


def test_no_ids_hosts_or_emails() -> None:
    text = _text()
    assert not GUID.search(text), "contains a GUID"
    assert not EMAIL.search(text), "contains an email address"
    assert not SUBSCRIPTION.search(text), "contains a /subscriptions/ path"
    assert not CLOUD_HOST.search(text), "contains a cloud host name"
    for host in URL.findall(text):
        assert host.startswith("<") or host.split(":")[0] in {"127.0.0.1", "localhost"}, host
