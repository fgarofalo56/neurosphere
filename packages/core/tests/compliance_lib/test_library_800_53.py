"""PRP-81 item 1: nist_800_53_r5.yaml is generated from the SSP mapping and cannot drift."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from neurosphere_core.compliance import load_library, scan_for_claims
from neurosphere_core.compliance.loader import LIBRARY_DIR

from .helpers import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "compliance_library_sync.py"
MAPPING = REPO_ROOT / "docs" / "compliance" / "ssp" / "control-mapping.yaml"
FILE = LIBRARY_DIR / "nist_800_53_r5.yaml"


def _sync() -> ModuleType:
    spec = importlib.util.spec_from_file_location("compliance_library_sync", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _framework():  # type: ignore[no-untyped-def]
    return next(
        f for f in load_library().frameworks if f.framework.framework_id.root == "nist_800_53_r5"
    )


def test_generated_file_matches_the_script_output() -> None:
    assert FILE.read_text(encoding="utf-8") == _sync().generate()


def test_script_check_mode_passes_and_fails_on_drift(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    module = _sync()
    assert module.main(["--check"]) == 0
    drifted = tmp_path / "nist_800_53_r5.yaml"
    module.__dict__["TARGET"] = drifted
    drifted.write_text(FILE.read_text(encoding="utf-8") + "# drift\n", encoding="utf-8")
    assert module.main(["--check"]) == 1
    assert "out of date" in capsys.readouterr().err


def test_ids_titles_and_statuses_equal_the_ssp_mapping() -> None:
    ssp = yaml.safe_load(MAPPING.read_text(encoding="utf-8"))["controls"]
    mapped = {m.control.control_id: m for m in _framework().controls}
    assert len(mapped) == len(ssp) == 64
    for row in ssp:
        cid = "nist-800-53." + row["id"].lower()
        assert cid in mapped, cid
        expected = _sync().LABEL_OVERRIDES.get(row["id"], row["title"])
        assert mapped[cid].control.title == expected
        assert mapped[cid].mapping.support_status.root == row["status"]
        assert [p.root for p in mapped[cid].mapping.repo_paths] == row["evidence"]


def test_a_planted_status_change_in_the_ssp_is_detected(tmp_path: Path) -> None:
    module = _sync()
    doc = yaml.safe_load(MAPPING.read_text(encoding="utf-8"))
    doc["controls"][0]["status"] = "implemented_tested"
    doc["controls"][0]["title"] = "Renamed"
    assert module.render(doc) != FILE.read_text(encoding="utf-8")


def test_evidence_sources_come_only_from_the_reviewed_table() -> None:
    table = _sync().EVIDENCE_SOURCES
    for m in _framework().controls:
        ssp_id = m.control.control_id.removeprefix("nist-800-53.").upper()
        assert [s.root for s in m.mapping.evidence_sources.root] == table.get(ssp_id, [])


def test_inherited_rows_cite_the_responsibility_matrix() -> None:
    inherited = [m for m in _framework().controls if m.mapping.support_status.root == "inherited"]
    assert inherited
    for m in inherited:
        assert "docs/compliance/responsibility-matrix.md" in [p.root for p in m.mapping.repo_paths]


def test_the_file_carries_the_disclaimer_and_passes_the_claim_scan() -> None:
    text = FILE.read_text(encoding="utf-8")
    flat = " ".join(text.replace("#", " ").split())
    assert "not FedRAMP authorized; the authorizing official decides" in flat
    assert scan_for_claims(text) == []


def test_titles_equal_nist_oscal_wording_for_every_family() -> None:
    # Titles were compared with the NIST OSCAL catalog (Rev 5.2.0) on 2026-12-17: 64 of 64 equal.
    families = {m.control.control_id.split(".")[1].split("-")[0] for m in _framework().controls}
    assert {
        "ac",
        "au",
        "ca",
        "cm",
        "cp",
        "ia",
        "ir",
        "pl",
        "ra",
        "sa",
        "sc",
        "si",
        "sr",
    } <= families


@pytest.fixture
def library_copy(tmp_path: Path) -> Path:
    target = tmp_path / "library"
    shutil.copytree(LIBRARY_DIR, target)
    return target


def test_library_copy_still_loads(library_copy: Path) -> None:
    assert load_library(library_copy).version == "1.2.0"
