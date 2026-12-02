"""PRP-82 item 2: nothing seeds the hosted everything-on environment (owner decision D20).

``hosted_demo_seed.py`` stays a demo-only tool: no hosted-profile option, a refusal of real-tenant
registrations before any network client is imported, and an evidence validator that rejects a
``seed.json``.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts" / "gates"
SEED = SCRIPTS / "hosted_demo_seed.py"
EVIDENCE = SCRIPTS / "hosted_profile_evidence.py"
DEPLOYMENT = "demo-0001"
CLIENT_MODULES = ("azure.cosmos", "azure.eventhub", "azure.identity", "httpx")


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _looks_like_path(value: object) -> bool:
    return isinstance(value, str) and ("/" in value or "\\" in value)


def test_seed_script_has_no_hosted_profile_option() -> None:
    gate = _load(SEED, "hosted_demo_seed_no_profile_pin")
    actions = gate.build_parser()._actions  # pyright: ignore[reportPrivateUsage]
    options = {opt for action in actions for opt in action.option_strings}
    assert not {o for o in options if "everything" in o or "hosted" in o}
    for action in actions:
        values = [str(c) for c in (action.choices or ())]
        # A path default embeds the checkout directory name (worktrees are named after the PRP),
        # so only non-path defaults are scanned.
        if not isinstance(action.default, Path) and not _looks_like_path(action.default):
            values.append(str(action.default))
        assert not any("everything" in v for v in values), action.option_strings
    # The one --profile option sizes the synthetic world; it never names a hosted profile.
    profile = next(a for a in actions if "--profile" in a.option_strings)
    assert tuple(profile.choices or ()) == ("small", "demo")
    text = SEED.read_text(encoding="utf-8")
    assert "everything-on" not in text and "hostedProfile" not in text


def test_seed_refuses_a_real_tenant_registration_before_importing_any_client(
    tmp_path: Path,
) -> None:
    registration = tmp_path / "registration.json"
    registration.write_text(
        json.dumps({"deployment_id": DEPLOYMENT, "data_mode": "real-tenant"}), encoding="utf-8"
    )
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('seed_probe', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "sys.modules['seed_probe'] = module\n"
        "spec.loader.exec_module(module)\n"
        "code = module.main(['--demo-environment', sys.argv[2], '--operator-object-id', 'x',\n"
        "    '--registration', sys.argv[3]], env={'NS_LIVE_APPROVED': '1'})\n"
        f"loaded = [n for n in {CLIENT_MODULES!r} if n in sys.modules]\n"
        "print(code, loaded)\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-I", str(probe), str(SEED), DEPLOYMENT, str(registration)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "2 []", proc.stdout
    assert "real-tenant data is never seeded" in proc.stderr


def _write_json(path: Path, doc: Any) -> None:
    path.write_text(json.dumps(doc), encoding="utf-8")


def _evidence_dir(tmp_path: Path) -> Path:
    root = tmp_path / "2026-12-01-rcx"
    root.mkdir()
    _write_json(
        root / "plan.json", {"plan_hash": "ab" * 32, "image_tag": "rcx", "date": "2026-12-01"}
    )
    _write_json(
        root / "sources.json",
        {
            "sources": {
                "gateway": {"result": "PASS", "reason": "gateway_present", "counts": {"n": 2}}
            }
        },
    )
    _write_json(
        root / "nav-walk.json",
        [{"route": "/map", "status": "pass", "rows_seen": 3, "allowed_reason": ""}],
    )
    _write_json(
        root / "copilot.json", {"copilot": "answered", "answer_length": 9, "citation_count": 1}
    )
    _write_json(root / "build.json", {"image_tag": "rcx", "served_asset_hash": "a1b2c3d4"})
    _write_json(root / "image-build.json", {"image_tag": "rcx", "asset_hash": "a1b2c3d4"})
    (root / "README.md").write_text("Operator run: counts and names only.\n", encoding="utf-8")
    return root


def test_evidence_validator_accepts_sources_json_and_rejects_seed_json(tmp_path: Path) -> None:
    validator = _load(EVIDENCE, "hosted_profile_evidence_no_seed_pin")
    root = _evidence_dir(tmp_path)
    assert validator.validate(root) == []
    _write_json(root / "seed.json", {"records": 5})
    problems = validator.validate(root)
    assert any("seed.json" in p and "D20" in p for p in problems), problems
    (root / "seed.json").unlink()
    assert validator.validate(root) == []
