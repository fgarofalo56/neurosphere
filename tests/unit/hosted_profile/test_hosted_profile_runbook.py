"""PRP-82 item 5: the everything-on runbook only uses real commands and holds no real-looking ids.

Parses the fenced code blocks of ``docs/deploy/hosted-everything-on.md`` and feeds every
``hosted_demo.py``, ``hosted_real_tenant.py`` and ``hosted_profile_evidence.py`` command to the
script's own ``build_parser()``. Nothing runs ``main``, so no ``az`` call is made and
``NS_LIVE_APPROVED`` is not needed.
"""

from __future__ import annotations

import importlib.util
import re
import shlex
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[3]
GATES = ROOT / "scripts" / "gates"
RUNBOOK = ROOT / "docs" / "deploy" / "hosted-everything-on.md"
WORKFLOW = ROOT / ".github" / "workflows" / "deploy-hosted.yml"
HOSTED_SPECS = ROOT / "frontend" / "tests" / "hosted"

GUID = re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
FENCE = re.compile(r"^```[a-zA-Z]*\n(.*?)^```", re.DOTALL | re.MULTILINE)
CODE_SPAN = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
REAL_URL = re.compile(r"https?://(?!<)")
ENV_ASSIGNMENT = re.compile(r"^[A-Z][A-Z0-9_]*=")

SCRIPTS = ("hosted_demo", "hosted_real_tenant", "hosted_profile_evidence")


def _load(name: str) -> ModuleType:
    if str(GATES) not in sys.path:
        sys.path.insert(0, str(GATES))
    spec = importlib.util.spec_from_file_location(
        f"_everything_on_runbook_{name}", GATES / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _commands() -> Iterator[list[str]]:
    """Every shell command in the fenced blocks, backslash continuations joined."""
    text = RUNBOOK.read_text(encoding="utf-8")
    for block in FENCE.findall(text):
        if block.lstrip().startswith(("flowchart", "graph")):
            continue
        joined = re.sub(r"\\\n\s*", " ", block)
        for line in joined.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                yield shlex.split(line)


def _script_args(tokens: list[str], script: str) -> list[str] | None:
    for i, tok in enumerate(tokens):
        if tok == f"scripts/gates/{script}.py":
            return tokens[i + 1 :]
    return None


def _script_commands(script: str) -> list[list[str]]:
    found = [args for t in _commands() if (args := _script_args(t, script)) is not None]
    return found


def test_runbook_exists_with_required_sections() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    for heading in (
        "## 1. Prerequisites",
        "## 2. Ordered steps",
        "## 3. Troubleshooting",
        "## 4. Real tenant data versus fixture",
        "## 5. Copilot",
        "## 6. Not run by this PRP",
    ):
        assert heading in text, heading
    for step in range(1, 12):
        assert f"### Step {step}." in text, f"missing step {step}"
    assert "```mermaid" in text
    assert "No step below was run by PRP-82" in text


@pytest.mark.parametrize("script", SCRIPTS)
def test_every_script_command_parses_against_the_real_parser(script: str) -> None:
    parser = _load(script).build_parser()
    commands = _script_commands(script)
    assert commands, f"{script}.py is not used in the runbook"
    for args in commands:
        assert args, f"{script}.py without a subcommand"
        parser.parse_args(args)  # exits (SystemExit) on an unknown flag or choice


def test_the_documented_subcommands_are_all_present() -> None:
    demo = {args[0] for args in _script_commands("hosted_demo")}
    assert {"plan", "grant-model-access", "teardown"} <= demo
    assert {args[0] for args in _script_commands("hosted_real_tenant")} == {"verify"}
    assert {args[0] for args in _script_commands("hosted_profile_evidence")} == {
        "image-build",
        "validate",
    }


def test_plan_command_selects_the_profile_on_real_tenant() -> None:
    parser = _load("hosted_demo").build_parser()
    plans = [a for a in _script_commands("hosted_demo") if a[0] == "plan"]
    assert plans
    for args in plans:
        ns = parser.parse_args(args)
        assert ns.hosted_profile == "everything-on"
        assert ns.data_mode == "real-tenant"
        assert ns.customer_id != "synthco"
        assert ns.copilot_mode in {"approved_endpoint", "foundry_agent"}
        assert ns.search_provider == "azure" and ns.search_service


def test_no_seed_or_seed_access_command() -> None:
    for tokens in _commands():
        joined = " ".join(tokens)
        assert "hosted_demo_seed" not in joined, joined
        assert "seed-access" not in tokens, joined
        assert "hosted_purge_synthetic" not in joined, joined
        assert "--demo-environment" not in tokens, joined
    text = RUNBOOK.read_text(encoding="utf-8")
    assert "no seed step and no `seed-access` step" in text.replace("\n", " ")
    assert "D20" in text


def test_workflow_dispatch_command_uses_real_inputs_and_variables_are_documented() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    runs = [t for t in _commands() if t[:3] == ["gh", "workflow", "run"]]
    assert runs
    for tokens in runs:
        assert tokens[3] == "deploy-hosted.yml"
        inputs = {t.split("=", 1)[0] for t in tokens if "=" in t}
        assert inputs <= {"image_tag", "apply"}
        for name in inputs:
            assert re.search(rf"^      {name}:\s*$", workflow, re.MULTILINE), name
    text = RUNBOOK.read_text(encoding="utf-8")
    for variable in (
        "NS_HOSTED_PROFILE",
        "NS_HOSTED_DATA_MODE",
        "NS_HOSTED_CUSTOMER_ID",
        "NS_HOSTED_COPILOT_MODE",
        "NS_HOSTED_COPILOT_DEPLOYMENT",
        "NS_HOSTED_SEARCH_PROVIDER",
        "NS_HOSTED_SEARCH_SERVICE",
    ):
        assert f"`{variable}`" in text, variable


def test_walk_command_names_a_real_spec_and_required_env() -> None:
    walks = [t for t in _commands() if "playwright" in t and "-c" in t]
    assert walks
    for tokens in walks:
        env = {t.split("=", 1)[0] for t in tokens if ENV_ASSIGNMENT.match(t)}
        assert {"NS_HOSTED_URL", "NS_HOSTED_IMAGE_TAG", "NS_HOSTED_EVIDENCE_DIR"} <= env
        assert "playwright.hosted.config.ts" in tokens
        assert (ROOT / "frontend" / "playwright.hosted.config.ts").is_file()
        assert (HOSTED_SPECS / f"{tokens[-1]}.spec.ts").is_file(), tokens[-1]


def test_evidence_directory_arguments_use_the_documented_layout() -> None:
    parser = _load("hosted_profile_evidence").build_parser()
    for args in _script_commands("hosted_profile_evidence"):
        ns = parser.parse_args(args)
        path = ns.directory if ns.command == "validate" else ns.out.parent
        assert path.as_posix().startswith("docs/evidence/hosted/<yyyy-mm-dd>-<image-tag>")


def test_no_guid_shaped_placeholder_or_real_looking_id() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    assert not GUID.search(text), "a GUID"
    assert not EMAIL.search(text), "an email address"
    assert not re.search(r"/subscriptions/[0-9a-fA-F]{8}", text), "a subscription resource id"
    for placeholder in re.findall(r"<([^<>\s]+)>", text):
        assert re.fullmatch(r"[a-z][a-z0-9-]*", placeholder), placeholder


def test_doc_conventions() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    for span in CODE_SPAN.findall(text):
        assert "\\" not in span, f"backslash in code span: {span!r}"
    assert not REAL_URL.search(text), "a non-placeholder URL"
    assert "—" not in text, "em-dash"
    for target in LINK.findall(text):
        assert not target.startswith("/"), f"root-relative link {target}"
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        assert (RUNBOOK.parent / target.split("#", 1)[0]).resolve().exists(), target


def test_runbook_states_what_was_not_run() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    section = text.split("## 6. Not run by this PRP", 1)[1]
    assert section.count("OPEN") >= 8
    for needle in ("deploy-hosted.yml", "grant-model-access", "verify", "walk", "copilot"):
        assert needle in section, needle


def test_mcp_and_copilot_guidance_is_present() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    for needle in (
        "copilotEndpoint",
        "copilotDeployment",
        "copilotMode",
        "NS_MCP_AUDIENCES",
        "application ID URI",
        "private API host",
    ):
        assert needle in text, needle
