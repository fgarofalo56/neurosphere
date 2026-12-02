"""PRP-82 item 1c: deploy-hosted.yml hands the profile variables to plan and deploy. Offline."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
GATES = ROOT / "scripts" / "gates"
WORKFLOW = ROOT / ".github" / "workflows" / "deploy-hosted.yml"

# (env name, repository variable, CLI flag)
WIRING = (
    ("HOSTED_PROFILE", "NS_HOSTED_PROFILE", "--hosted-profile"),
    ("SEARCH_PROVIDER", "NS_HOSTED_SEARCH_PROVIDER", "--search-provider"),
    ("SEARCH_SERVICE", "NS_HOSTED_SEARCH_SERVICE", "--search-service"),
)
# The step that builds the argument list in each job.
JOBS = ("plan", "apply")


def _load() -> ModuleType:
    if str(GATES) not in sys.path:
        sys.path.insert(0, str(GATES))
    spec = importlib.util.spec_from_file_location(
        "hosted_demo_workflow_wiring_under_test", GATES / "hosted_demo.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["hosted_demo_workflow_wiring_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load()


@pytest.fixture(scope="module")
def jobs() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def _args_step(job: dict[str, Any]) -> dict[str, Any]:
    steps = [s for s in job["steps"] if "add --data-mode" in str(s.get("run", ""))]
    assert len(steps) == 1
    return steps[0]


@pytest.mark.parametrize("job_name", JOBS)
@pytest.mark.parametrize(("env_name", "variable", "flag"), WIRING)
def test_variable_maps_into_env(
    jobs: dict[str, Any], job_name: str, env_name: str, variable: str, flag: str
) -> None:
    env = _args_step(jobs[job_name])["env"]
    assert env[env_name] == "${{ vars." + variable + " }}"


@pytest.mark.parametrize("job_name", JOBS)
@pytest.mark.parametrize(("env_name", "variable", "flag"), WIRING)
def test_flag_added_through_the_skip_empty_helper(
    jobs: dict[str, Any], job_name: str, env_name: str, variable: str, flag: str
) -> None:
    script = str(_args_step(jobs[job_name])["run"])
    # The add helper only appends when the value is non-empty, so an unset variable adds nothing.
    assert 'if [ -n "$2" ]; then' in script
    assert f'add {flag} "${env_name}"' in script
    # Values reach the script through env, never interpolated into the script body.
    assert "${{" not in script
    assert f"{flag}=" not in script


@pytest.mark.parametrize("job_name", JOBS)
def test_unset_variables_leave_other_arguments_untouched(
    jobs: dict[str, Any], job_name: str
) -> None:
    lines = [ln.strip() for ln in str(_args_step(jobs[job_name])["run"]).splitlines()]
    flags = {f for _, _, f in WIRING}
    new = [ln for ln in lines if ln.startswith("add ") and ln.split()[1] in flags]
    assert len(new) == len(WIRING)
    assert all(ln.endswith('"') for ln in new)


@pytest.mark.parametrize("command", ["plan", "deploy"])
def test_flags_exist_in_hosted_demo_parser(command: str) -> None:
    base = [
        command,
        "--subscription",
        "00000000-0000-0000-0000-000000000000",
        "--operator",
        "tester",
    ]
    ns = mod.build_parser().parse_args(
        [
            *base,
            "--hosted-profile",
            "everything-on",
            "--search-provider",
            "azure",
            "--search-service",
            "svc",
        ]
    )
    assert ns.hosted_profile == "everything-on"
    assert ns.search_provider == "azure"
    assert ns.search_service == "svc"
