"""PRP-129 criterion 8 and item 5: the composite Action's declared contract and the sample
workflow's permissions."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ACTION_DIR = ROOT / "integrations" / "github-action"
ACTION = yaml.safe_load((ACTION_DIR / "action.yml").read_text(encoding="utf-8"))
WORKFLOW = yaml.safe_load((ACTION_DIR / "examples" / "workflow.yml").read_text(encoding="utf-8"))

INPUTS = {
    "api-url",
    "api-scope",
    "tenant-id",
    "client-id",
    "cloud",
    "agent-id",
    "agent-version-id",
    "semver",
    "config-hash",
    "config-file",
    "environment",
    "run-ref",
    "fail-on-unknown",
    "timeout-seconds",
}


def test_inputs_and_outputs_are_declared() -> None:
    assert set(ACTION["inputs"]) == INPUTS
    assert set(ACTION["outputs"]) == {"result", "exit-code", "check-id", "reasons"}
    assert ACTION["inputs"]["fail-on-unknown"]["default"] == "true"
    for name in ("api-url", "api-scope", "tenant-id", "client-id"):
        assert ACTION["inputs"][name]["required"] is True
    for output in ACTION["outputs"].values():
        assert output["value"].startswith("${{ steps.check.outputs.")


def test_no_input_takes_a_secret() -> None:
    for name in ACTION["inputs"]:
        assert not re.search(r"secret|password|token|key", name), name


def test_composite_step_passes_inputs_only_through_the_environment() -> None:
    assert ACTION["runs"]["using"] == "composite"
    (step,) = ACTION["runs"]["steps"]
    script = step["run"]
    assert "${{" not in script  # no input interpolated into the shell script
    assert "echo" not in script and "set -x" not in script
    for name in INPUTS:
        key = "NS_INPUT_" + name.upper().replace("-", "_")
        assert step["env"][key] == "${{ inputs." + name + " }}"
    assert all("uses" not in s for s in ACTION["runs"]["steps"])  # no third-party action


def test_client_is_stdlib_only_and_never_prints_a_token() -> None:
    source = (ACTION_DIR / "check.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    allowed = {
        "__future__",
        "hashlib",
        "json",
        "os",
        "re",
        "socket",
        "sys",
        "time",
        "urllib.error",
        "urllib.parse",
        "urllib.request",
        "dataclasses",
        "typing",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert {a.name for a in node.names} <= allowed
        elif isinstance(node, ast.ImportFrom):
            assert node.module in allowed
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print":
            names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            assert not names & {"access", "assertion", "request_token", "value"}
    assert "add-mask" not in source  # nothing to mask: the token is never written anywhere


def test_sample_workflow_requests_only_what_the_flow_needs() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read", "id-token": "write"}
    text = (ACTION_DIR / "examples" / "workflow.yml").read_text(encoding="utf-8")
    assert "secrets." not in text
    for job in WORKFLOW["jobs"].values():
        for step in job.get("steps", []):
            uses = step.get("uses")
            if uses and uses.startswith("actions/"):
                assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", uses), uses
    check = next(s for s in WORKFLOW["jobs"]["registration-check"]["steps"] if s.get("id"))
    assert "fail-on-unknown" not in check["with"]  # the default (true) stands
