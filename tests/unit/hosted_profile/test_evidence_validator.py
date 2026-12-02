"""PRP-82 item 4: the offline validator for hosted-profile evidence directories.

Forbidden values are built by concatenation at runtime so no committed literal looks like a real
GUID, token or resource id.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "gates" / "hosted_profile_evidence.py"

TAG = "rc7"
DATE = "2026-12-01"
DIRNAME = f"{DATE}-{TAG}"
HASH = "Dk3_x-9Q"  # the shape Vite emits: 8 characters of base64url

GUID = "1234abcd" + "-" + "12ab" + "-" + "34cd" + "-" + "56ef" + "-" + "123456789abc"
HOST = "http" + "s://" + "example.invalid/path"
JWT_LIKE = "ey" + "J" + "hbGciOiJub25lIn0"
RESOURCE_ID = "/" + "subscriptions" + "/" + "fake-sub"
AZURE_HOST = "myacct" + "." + "blob.core" + "." + "windows.net"
VAULT_HOST = "foo" + "." + "vault" + "." + "azure.net"
OPENAI_HOST = "myacct" + "." + "openai" + "." + "azure.com"
COM_HOST = "api" + "." + "example" + "." + "com"


def load() -> ModuleType:
    name = "hosted_profile_evidence_under_test"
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


@pytest.fixture
def evidence(tmp_path: Path) -> Path:
    root = tmp_path / DIRNAME
    root.mkdir()
    write_json(root / "plan.json", {"plan_hash": "ab" * 32, "image_tag": TAG, "date": DATE})
    write_json(
        root / "sources.json",
        {
            "sources": {
                "gateway": {
                    "result": "PASS",
                    "reason": "gateway_present",
                    "counts": {"gateways": 2},
                },
                "billing": {"result": "OPEN", "reason": "source_not_connected", "counts": {}},
            }
        },
    )
    write_json(
        root / "nav-walk.json",
        [
            {"route": "/map", "status": "pass", "rows_seen": 12, "allowed_reason": ""},
            {
                "route": "/billing",
                "status": "pass",
                "rows_seen": 0,
                "allowed_reason": "source not connected (PRP-139)",
            },
        ],
    )
    write_json(
        root / "copilot.json", {"copilot": "answered", "answer_length": 240, "citation_count": 3}
    )
    write_json(root / "build.json", {"image_tag": TAG, "served_asset_hash": HASH})
    write_json(root / "image-build.json", {"image_tag": TAG, "asset_hash": HASH})
    (root / "README.md").write_text("Operator run: counts and names only.\n", encoding="utf-8")
    return root


def problems(root: Path) -> list[str]:
    return load().validate(root)


def test_complete_directory_passes(evidence: Path) -> None:
    assert problems(evidence) == []
    assert load().main(["validate", str(evidence)]) == 0


def test_copilot_open_with_reason_passes(evidence: Path) -> None:
    write_json(
        evidence / "copilot.json", {"copilot": "open", "reason": "no model deployment approved"}
    )
    assert problems(evidence) == []


def test_copilot_open_without_reason_fails(evidence: Path) -> None:
    write_json(evidence / "copilot.json", {"copilot": "open"})
    assert any("reason" in p for p in problems(evidence))


@pytest.mark.parametrize(
    ("value", "label"),
    [
        (GUID, "GUID"),
        (HOST, "URL host"),
        (JWT_LIKE, "JWT"),
        (RESOURCE_ID, "resource id"),
        ("api_key=" + "A1b2C3d4" * 3, "key-shaped"),
    ],
)
def test_forbidden_value_fails_in_any_file(evidence: Path, value: str, label: str) -> None:
    (evidence / "README.md").write_text(f"note {value}\n", encoding="utf-8")
    found = problems(evidence)
    assert any("README.md" in p and label.split()[0].lower() in p.lower() for p in found), found
    assert load().main(["validate", str(evidence)]) == 1


def test_plan_hash_is_not_key_shaped(evidence: Path) -> None:
    write_json(evidence / "plan.json", {"plan_hash": "0f" * 32, "image_tag": TAG, "date": DATE})
    assert problems(evidence) == []


def test_nav_failure_fails(evidence: Path) -> None:
    write_json(
        evidence / "nav-walk.json",
        [
            {"route": "/map", "status": "pass", "rows_seen": 3, "allowed_reason": ""},
            {"route": "/billing", "status": "fail", "rows_seen": 1, "allowed_reason": ""},
        ],
    )
    found = problems(evidence)
    assert any("did not pass" in p for p in found)
    assert any("pass count 1" in p for p in found)


def test_pass_count_mismatch_fails(evidence: Path) -> None:
    write_json(
        evidence / "nav-walk.json",
        {"route_count": 3, "routes": [{"route": "/map", "status": "pass", "rows_seen": 3}]},
    )
    assert any("does not equal route count 3" in p for p in problems(evidence))


def test_empty_route_needs_a_reason(evidence: Path) -> None:
    write_json(evidence / "nav-walk.json", [{"route": "/map", "status": "pass", "rows_seen": 0}])
    assert any("allowed_reason" in p for p in problems(evidence))


def test_seed_json_fails(evidence: Path) -> None:
    write_json(evidence / "seed.json", {"records": 5})
    assert any("seed.json" in p and "D20" in p for p in problems(evidence))


def test_nested_seed_json_fails(evidence: Path) -> None:
    (evidence / "extra").mkdir()
    write_json(evidence / "extra" / "seed.json", {"records": 5})
    assert any("seed.json" in p for p in problems(evidence))


def test_stale_build_fails(evidence: Path) -> None:
    write_json(evidence / "build.json", {"image_tag": TAG, "served_asset_hash": "OldHash1"})
    assert any("stale" in p for p in problems(evidence))


def test_walk_tag_mismatch_fails(evidence: Path) -> None:
    write_json(evidence / "build.json", {"image_tag": "rc1", "served_asset_hash": HASH})
    found = problems(evidence)
    assert any("build.json: image_tag does not equal" in p for p in found), found


def test_image_build_tag_mismatch_fails(evidence: Path) -> None:
    write_json(evidence / "image-build.json", {"image_tag": "rc1", "asset_hash": HASH})
    found = problems(evidence)
    assert any("image-build.json: image_tag does not equal" in p for p in found), found


def test_old_served_build_shape_fails(evidence: Path) -> None:
    write_json(evidence / "build.json", {"served_build": TAG})
    found = problems(evidence)
    assert any("served_asset_hash is required" in p for p in found), found


SAMPLE_INDEX = (
    '<!doctype html><html><head><link rel="stylesheet" href="/assets/index-B3xQ_9aZ.css">'
    '<script type="module" crossorigin src="/assets/index-Dk3_x-9Q.js"></script>'
    '<link rel="modulepreload" href="/assets/vendor-AbCdEf12.js"></head><body></body></html>'
)


def test_extract_asset_hash_from_vite_index() -> None:
    assert load().extract_asset_hash(SAMPLE_INDEX) == HASH
    assert load().extract_asset_hash("<html></html>") is None


def test_image_build_writes_record(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text(SAMPLE_INDEX, encoding="utf-8")
    out = tmp_path / "ev" / "image-build.json"
    argv = ["image-build", "--image-tag", TAG, "--index-html", str(index), "--out", str(out)]
    assert load().main(argv) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == {"image_tag": TAG, "asset_hash": HASH}


def test_image_build_without_entry_asset_fails(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text("<html></html>", encoding="utf-8")
    out = tmp_path / "image-build.json"
    argv = ["image-build", "--image-tag", TAG, "--index-html", str(index), "--out", str(out)]
    assert load().main(argv) == 1
    assert not out.exists()


def test_image_build_help_carries_docker_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        load().main(["image-build", "--help"])
    out = capsys.readouterr().out
    assert "docker run --rm --entrypoint cat" in out
    assert "/frontend:<tag> /usr/share/nginx/html/index.html" in out


def test_ts_and_python_entry_regex_agree() -> None:
    root = Path(__file__).resolve().parents[3]
    ts = (root / "frontend" / "tests" / "hosted" / "nav-walk-support.ts").read_text(
        encoding="utf-8"
    )
    assert load().ENTRY_ASSET_RE.pattern.replace("/", "\\/") in ts


def test_directory_name_must_match_plan(evidence: Path) -> None:
    renamed = evidence.rename(evidence.parent / "2026-12-01-other")
    assert any("directory name" in p for p in problems(renamed))


@pytest.mark.parametrize(
    "name",
    [
        "plan.json",
        "sources.json",
        "nav-walk.json",
        "copilot.json",
        "build.json",
        "image-build.json",
        "README.md",
    ],
)
def test_missing_file_fails(evidence: Path, name: str) -> None:
    (evidence / name).unlink()
    assert any(p.startswith(f"{name}: missing") for p in problems(evidence))


def test_sources_need_a_known_result(evidence: Path) -> None:
    write_json(evidence / "sources.json", {"sources": {"gateway": {"result": "MAYBE"}}})
    assert any("PASS, OPEN or FAIL" in p for p in problems(evidence))


def test_not_a_directory_is_refused(tmp_path: Path) -> None:
    assert load().main(["validate", str(tmp_path / "missing")]) == 2


@pytest.mark.parametrize("host", [AZURE_HOST, VAULT_HOST, OPENAI_HOST, COM_HOST])
def test_bare_host_fails(evidence: Path, host: str) -> None:
    write_json(evidence / "extra.json", {"endpoint": host})
    found = problems(evidence)
    assert any("extra.json" in p and "host name" in p for p in found), found


def test_unicode_escaped_guid_in_json_fails(evidence: Path) -> None:
    escaped = "".join("\\u" + format(ord(c), "04x") for c in GUID)
    (evidence / "extra.json").write_text('{"id": "' + escaped + '"}\n', encoding="utf-8")
    found = problems(evidence)
    assert any("extra.json" in p and "GUID" in p for p in found), found


def test_sha256_prefixed_plan_hash_passes(evidence: Path) -> None:
    for prefix in ("sha256-", "sha256:"):
        write_json(
            evidence / "plan.json",
            {"plan_hash": prefix + "0f" * 32, "image_tag": TAG, "date": DATE},
        )
        assert problems(evidence) == []


def test_secret_in_nested_non_seed_file_fails(evidence: Path) -> None:
    (evidence / "logs").mkdir()
    (evidence / "logs" / "run.txt").write_text("note " + GUID + "\n", encoding="utf-8")
    assert any("logs/run.txt" in p and "GUID" in p for p in problems(evidence))


def test_non_utf8_file_is_flagged(evidence: Path) -> None:
    (evidence / "blob.bin").write_bytes(b"\xff\xfe\x00bad")
    assert any("blob.bin" in p and "UTF-8" in p for p in problems(evidence))


def test_image_tag_and_file_names_are_not_hosts(evidence: Path) -> None:
    tag = "0.1.0-rc.6"
    root = evidence.rename(evidence.parent / f"{DATE}-{tag}")
    write_json(root / "plan.json", {"plan_hash": "ab" * 32, "image_tag": tag, "date": DATE})
    write_json(root / "build.json", {"image_tag": tag, "served_asset_hash": HASH})
    write_json(root / "image-build.json", {"image_tag": tag, "asset_hash": HASH})
    (root / "README.md").write_text(
        "See nav-walk.json, build.json and README.md; routes /map and /billing.\n",
        encoding="utf-8",
    )
    assert problems(root) == []
