"""PRP-128 item 3: subcategory rows added to the NIST AI RMF file; the 19 category rows pinned."""

from __future__ import annotations

import re

from neurosphere_core.compliance import load_library, scan_for_claims
from neurosphere_core.compliance.loader import LIBRARY_DIR

from .helpers import REPO_ROOT

FILE = LIBRARY_DIR / "nist_ai_rmf.yaml"

# The 19 category rows shipped by PRP-56, with their support status and evidence sources.
ORIGINAL = {
    "nist-ai-rmf.govern-1": ("implemented_tested", ("audit_chain", "hitl_decisions")),
    "nist-ai-rmf.govern-2": ("implemented_tested", ("catalog_ownership",)),
    "nist-ai-rmf.govern-3": ("customer", ()),
    "nist-ai-rmf.govern-4": ("customer", ()),
    "nist-ai-rmf.govern-5": ("customer", ()),
    "nist-ai-rmf.govern-6": ("customer", ()),
    "nist-ai-rmf.map-1": ("implemented_tested", ("catalog_ownership",)),
    "nist-ai-rmf.map-2": ("customer", ()),
    "nist-ai-rmf.map-3": ("implemented_tested", ("cost_attribution", "evaluation_results")),
    "nist-ai-rmf.map-4": ("customer", ("catalog_ownership",)),
    "nist-ai-rmf.map-5": ("customer", ()),
    "nist-ai-rmf.measure-1": ("implemented_tested", ("evaluation_results",)),
    "nist-ai-rmf.measure-2": ("implemented_tested", ("evaluation_results",)),
    "nist-ai-rmf.measure-3": ("implemented_tested", ("evaluation_results", "audit_chain")),
    "nist-ai-rmf.measure-4": ("customer", ()),
    "nist-ai-rmf.manage-1": ("implemented_tested", ("hitl_decisions",)),
    "nist-ai-rmf.manage-2": ("customer", ()),
    "nist-ai-rmf.manage-3": ("customer", ()),
    "nist-ai-rmf.manage-4": (
        "implemented_tested",
        ("audit_chain", "hitl_decisions", "configuration_findings"),
    ),
}

# Subcategory counts per function in NIST AI 100-1 (read 2026-12-19): an added id must exist there.
SUBCATEGORIES = {
    "govern": {1: 7, 2: 3, 3: 2, 4: 3, 5: 2, 6: 2},
    "map": {1: 6, 2: 3, 3: 5, 4: 2, 5: 2},
    "measure": {1: 3, 2: 13, 3: 3, 4: 3},
    "manage": {1: 4, 2: 4, 3: 2, 4: 3},
}
SUB_ID = re.compile(r"nist-ai-rmf\.(govern|map|measure|manage)-(\d)\.(\d{1,2})")
# Rows that wait on an unmerged PRP (PRP-129 gate, PRP-130 attestation campaigns).
PLANNED = {"nist-ai-rmf.govern-1.5", "nist-ai-rmf.manage-1.1"}


def _rows():  # type: ignore[no-untyped-def]
    fw = load_library().framework("nist_ai_rmf")
    assert fw is not None
    return fw.controls


def test_the_original_19_rows_are_unchanged_and_first() -> None:
    rows = _rows()
    first = rows[: len(ORIGINAL)]
    assert [m.control.control_id for m in first] == list(ORIGINAL)
    for m in first:
        status, sources = ORIGINAL[m.control.control_id]
        assert m.mapping.support_status.root == status, m.control.control_id
        assert tuple(s.root for s in m.mapping.evidence_sources.root) == sources


def test_added_rows_are_subcategories_that_exist_in_the_publication() -> None:
    added = _rows()[len(ORIGINAL) :]
    assert len(added) == 15
    for m in added:
        match = SUB_ID.fullmatch(m.control.control_id)
        assert match, m.control.control_id
        function, category, sub = match.group(1), int(match.group(2)), int(match.group(3))
        assert 1 <= sub <= SUBCATEGORIES[function][category], m.control.control_id


def test_added_rows_cite_existing_paths_and_a_test() -> None:
    for m in _rows()[len(ORIGINAL) :]:
        cid = m.control.control_id
        status = m.mapping.support_status.root
        paths = [p.root for p in m.mapping.repo_paths]
        if cid in PLANNED:
            assert status == "planned", cid
        if status == "implemented_tested":
            assert any("/tests/" in p for p in paths), cid
        for p in paths:
            assert (REPO_ROOT / p).exists(), p


def test_file_header_and_no_claim() -> None:
    text = FILE.read_text(encoding="utf-8")
    assert scan_for_claims(text) == []
    assert "Licence:" in text and "NIST.AI.100-1" in text
    assert load_library().control("nist-ai-rmf.govern-1.6") is not None
