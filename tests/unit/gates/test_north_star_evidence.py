"""PRP-109 item 6: the offline validator for hosted north-star evidence directories.

Forbidden values are assembled at runtime so no committed literal looks like a credential, an
identifier or a host (gitleaks, detectors).
"""

from __future__ import annotations

import importlib.util
import json
import sys
import uuid
from copy import deepcopy
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "gates" / "north_star_evidence.py"
TAG = "rc7"
DATE = "2026-12-04"
DIRNAME = f"{DATE}-{TAG}"
STEPS = (
    "registered",
    "approved",
    "captured",
    "classified",
    "violation_opened",
    "notified",
    "fix_proposed",
    "fix_approved",
    "fix_verified",
    "violation_resolved",
)
AT = "2026-12-04T10:00:00Z"


def load() -> ModuleType:
    name = "north_star_evidence_under_test"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def write_json(path: Path, doc: Any) -> None:
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _step_rows() -> list[dict[str, Any]]:
    return [
        {"step": s, "status": "present", "at": AT, "ids": [str(uuid.uuid4())], "reason": None}
        for s in STEPS
    ]


def _trail_rows() -> list[dict[str, Any]]:
    return [
        {"step": s, "status": "present", "at": AT, "audit_ids": [str(uuid.uuid4())], "refs": []}
        for s in STEPS
    ]


@pytest.fixture
def evidence(tmp_path: Path) -> Path:
    root = tmp_path / DIRNAME
    root.mkdir()
    checks = [
        {"component": c, "status": "ok", "detail": "checked"}
        for c in ("deployment-outputs", "key-wrap", "capture", "policy-evaluation", "notification")
    ]
    write_json(root / "readiness.json", {"result": "PASS", "checks": checks})
    write_json(
        root / "trail.json",
        {
            "violation_id": str(uuid.uuid4()),
            "domain_id": "commercial:acme:neurosphere:domain:north-star-acceptance",
            "steps": _trail_rows(),
            "complete": True,
            "chain_verified": True,
            "truncated": False,
        },
    )
    write_json(
        root / "steps.json",
        {
            "image_tag": TAG,
            "complete": True,
            "chain_verified": True,
            "steps": _step_rows(),
        },
    )
    write_json(
        root / "deliveries.json",
        {
            "webhook_configured": True,
            "deliveries": [{"delivery_id": str(uuid.uuid4()), "status": "delivered"}],
        },
    )
    (root / "playwright.md").write_text("Run of the north-star spec: 1 passed.\n", "utf-8")
    (root / "README.md").write_text("Operator-attended hosted north-star run.\n", "utf-8")
    return root


def problems_of(root: Path) -> list[str]:
    return load().validate(root)[0]


def edit(root: Path, name: str, change: Any) -> None:
    doc = read_json(root / name)
    change(doc)
    write_json(root / name, doc)


def test_complete_synthetic_directory_is_valid(evidence: Path) -> None:
    assert problems_of(evidence) == []
    assert load().main(["validate", "--require-complete", str(evidence)]) == 0


def test_missing_step_marked_present_is_rejected(evidence: Path) -> None:
    def drop(doc: dict[str, Any]) -> None:
        doc["steps"][2]["ids"] = []
        doc["steps"][3]["at"] = None

    edit(evidence, "steps.json", drop)
    problems = problems_of(evidence)
    assert any("'captured' is present without evidence ids" in p for p in problems)
    assert any("'classified' is present without an at timestamp" in p for p in problems)


def test_present_step_the_trail_calls_missing_is_rejected(evidence: Path) -> None:
    def miss(doc: dict[str, Any]) -> None:
        doc["steps"][4]["status"] = "missing"
        doc["complete"] = False

    edit(evidence, "trail.json", miss)
    problems = problems_of(evidence)
    assert any("'violation_opened' is present but the trail disagrees" in p for p in problems)
    assert any("complete differs from trail.json" in p for p in problems)


def test_complete_flag_must_match_steps(evidence: Path) -> None:
    def flip(doc: dict[str, Any]) -> None:
        doc["steps"][0]["status"] = "missing"

    edit(evidence, "steps.json", flip)
    assert any("complete does not match" in p for p in problems_of(evidence))


def test_open_without_reason_is_rejected_and_with_reason_is_valid(evidence: Path) -> None:
    def open_step(doc: dict[str, Any]) -> None:
        row = doc["steps"][5]
        row.update(status="open", at=None, ids=[], reason=None)
        doc["complete"] = False

    edit(evidence, "steps.json", open_step)
    edit(evidence, "trail.json", lambda d: d.update(complete=False))
    edit(evidence, "trail.json", lambda d: d["steps"][5].update(status="missing"))
    assert any("'notified' is open without a reason" in p for p in problems_of(evidence))

    edit(evidence, "steps.json", lambda d: d["steps"][5].update(reason="no webhook configured"))
    assert problems_of(evidence) == []
    # OPEN is recorded, not passed: --require-complete refuses it.
    assert load().main(["validate", str(evidence)]) == 0
    assert load().main(["validate", "--require-complete", str(evidence)]) == 1


def test_notified_present_needs_a_delivered_delivery(evidence: Path) -> None:
    write_json(
        evidence / "deliveries.json",
        {"webhook_configured": True, "deliveries": [{"delivery_id": "d1", "status": "failed"}]},
    )
    assert any("no delivery is delivered" in p for p in problems_of(evidence))


def test_present_steps_need_passing_readiness(evidence: Path) -> None:
    edit(
        evidence,
        "readiness.json",
        lambda d: d["checks"][1].update(status="FAIL"),
    )
    problems = problems_of(evidence)
    assert any("PASS needs component 'key-wrap'" in p for p in problems)
    edit(evidence, "readiness.json", lambda d: d.update(result="OPEN", reason="not run"))
    assert any("readiness is not PASS" in p for p in problems_of(evidence))


def test_wrong_order_and_missing_file_are_rejected(evidence: Path) -> None:
    def swap(doc: dict[str, Any]) -> None:
        doc["steps"][0], doc["steps"][1] = doc["steps"][1], doc["steps"][0]

    edit(evidence, "steps.json", swap)
    assert any("step 1 must be 'registered'" in p for p in problems_of(evidence))
    (evidence / "deliveries.json").unlink()
    assert "deliveries.json: missing" in problems_of(evidence)


def test_directory_and_tag_must_agree(evidence: Path, tmp_path: Path) -> None:
    edit(evidence, "steps.json", lambda d: d.update(image_tag="other"))
    assert any("image_tag does not equal" in p for p in problems_of(evidence))
    bad = tmp_path / "no-date"
    evidence.rename(bad)
    assert any("directory name must be" in p for p in problems_of(bad))


@pytest.mark.parametrize(
    ("label", "value"),
    [
        ("a JWT-like token", "ey" + "J" + "hbGciOiJub25lIn0"),
        ("a bearer credential", "Bearer " + "abcdefgh" + "12345678"),
        ("a key-shaped assignment", "client_secret" + "=" + "A1b2C3d4" * 3),
        ("a US SSN", "-".join(("123", "45", "6789"))),
        ("an e-mail address", "someone" + "@" + "example" + "." + "com"),
        ("a URL", "http" + "s://" + "example.invalid/x"),
        ("a host name", "api" + "." + "example" + "." + "com"),
        ("an Azure resource id", "/" + "subscriptions" + "/x"),
        ("a private key block", "-----BEGIN " + "RSA PRIVATE KEY-----"),
        ("a provider credential prefix", "gh" + "p_" + "A" * 24),
    ],
)
def test_credential_and_identifier_shapes_are_rejected(
    evidence: Path, label: str, value: str
) -> None:
    (evidence / "playwright.md").write_text(f"note {value}\n", "utf-8")
    assert any(label in p for p in problems_of(evidence))


def test_shape_hidden_in_json_unicode_escape_is_rejected(evidence: Path) -> None:
    secret = "ey" + "J" + "hbGciOiJub25lIn0"
    escaped = "".join(f"\\u{ord(c):04x}" for c in secret)
    path = evidence / "deliveries.json"
    raw = path.read_text(encoding="utf-8").replace('"delivered"', f'"{escaped}"')
    path.write_text(raw, "utf-8")
    assert any("JWT-like" in p for p in problems_of(evidence))


def test_session_and_token_files_are_rejected(evidence: Path) -> None:
    (evidence / "auth.json").write_text("{}", "utf-8")
    (evidence / "trace.har").write_text("{}", "utf-8")
    problems = problems_of(evidence)
    assert any("auth.json: session and token files" in p for p in problems)
    assert any("trace.har: session and token files" in p for p in problems)


def test_ids_and_audit_guids_are_not_flagged(evidence: Path) -> None:
    # Canonical ids, UUID audit ids and sha256 digests are the evidence, not secrets.
    edit(evidence, "steps.json", lambda d: d["steps"][0].update(ids=["sha256:" + "a1" * 32]))
    assert problems_of(evidence) == []


def test_cli_refuses_a_missing_directory(tmp_path: Path) -> None:
    assert load().main(["validate", str(tmp_path / "absent")]) == 2


def test_cli_reports_every_problem(evidence: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken = deepcopy(read_json(evidence / "steps.json"))
    broken["steps"][0]["ids"] = []
    write_json(evidence / "steps.json", broken)
    assert load().main(["validate", str(evidence)]) == 1
    assert "FAIL steps.json" in capsys.readouterr().out
