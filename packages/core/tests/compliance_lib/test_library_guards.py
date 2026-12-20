"""PRP-81 item 1: label length, licence header and tolerance for ids with no library file."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from neurosphere_core.compliance import LibraryLoadError, load_library
from neurosphere_core.compliance.loader import LIBRARY_DIR, MAX_LABEL_LENGTH

NEW_FILES = ("soc2_tsc", "iso_27001_annex_a", "gdpr", "nist_800_53_r5", "eu_ai_act", "iso_42001")


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "library"
    shutil.copytree(LIBRARY_DIR, target)
    return target


def _header(path: Path) -> str:
    lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            break
        lines.append(line)
    return "\n".join(lines)


@pytest.mark.parametrize("name", [n for n in NEW_FILES if (LIBRARY_DIR / f"{n}.yaml").exists()])
def test_new_files_carry_a_licence_header_comment(name: str) -> None:
    header = _header(LIBRARY_DIR / f"{name}.yaml")
    assert "Licence:" in header, f"{name}.yaml has no 'Licence:' line in its header comment"
    assert "source_retrieved" in header or "retrieved" in header.lower()


def test_a_header_without_a_licence_line_is_caught() -> None:
    assert "Licence:" not in _header_of("# only a note\nframework_id: gdpr\n")


def _header_of(text: str) -> str:
    out: list[str] = []
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        out.append(line)
    return "\n".join(out)


def test_no_claim_scan_over_runbook_and_mock_data() -> None:
    from neurosphere_core.compliance import scan_for_claims

    from .helpers import REPO_ROOT

    for rel in (
        "docs/runbooks/compliance-evidence.md",
        "frontend/tests/mock-api/features/compliance.ts",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        if rel.endswith(".ts"):  # scan the string literals (page data), not code identifiers
            text = "\n".join(re.findall(r'"([^"\n]*)"', text))
        assert scan_for_claims(text) == [], rel


def test_every_label_is_within_the_limit() -> None:
    for fw in load_library().frameworks:
        for m in fw.controls:
            assert len(m.control.title) <= MAX_LABEL_LENGTH, m.control.control_id


def test_an_overlong_label_is_rejected(tmp_path: Path) -> None:
    lib = _copy(tmp_path)
    path = lib / "sr_11_7.yaml"
    text = path.read_text(encoding="utf-8")
    first = next(
        ln for ln in text.splitlines() if ln.strip().startswith("title:") and ln.startswith("    ")
    )
    path.write_text(text.replace(first, "    title: " + "x" * 101, 1), encoding="utf-8")
    with pytest.raises(LibraryLoadError, match="label is 101 characters"):
        load_library(lib)


def test_framework_ids_with_no_file_are_tolerated_and_a_later_file_loads(tmp_path: Path) -> None:
    lib = _copy(tmp_path)
    before = {f.framework.framework_id.root for f in load_library(lib).frameworks}
    # iso_42001 has no library file (PRP-128: OPEN until a licensed copy is supplied).
    assert "iso_42001" not in before
    (lib / "iso_42001.yaml").write_text(
        "framework_id: iso_42001\n"
        "title: Temporary test framework\n"
        "framework_version: test\n"
        "source_url: https://example.com/iso-42001\n"
        'source_retrieved: "2026-12-17"\n'
        "controls:\n"
        "  - control_id: iso42001.test-1\n"
        "    title: A test control\n"
        "    support_status: customer\n"
        "    evidence_sources: []\n"
        "    repo_paths: []\n",
        encoding="utf-8",
    )
    after = {f.framework.framework_id.root for f in load_library(lib).frameworks}
    assert after == before | {"iso_42001"}
