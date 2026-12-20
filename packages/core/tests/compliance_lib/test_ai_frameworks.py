"""PRP-128 item 2: the EU AI Act library file, and ISO/IEC 42001 held back as OPEN."""

from __future__ import annotations

import re

from neurosphere_core.compliance import load_library, scan_for_claims
from neurosphere_core.compliance.loader import LIBRARY_DIR, MAX_LABEL_LENGTH
from neurosphere_core.compliance.models import PATH_REQUIRED_STATUSES

from .helpers import REPO_ROOT

EU_FILE = LIBRARY_DIR / "eu_ai_act.yaml"
# Article and annex numbers read from the EUR-Lex consolidated text of 27.07.2026 on 2026-12-19
# (PRP-128 facts file). A row outside this set was not read from the source.
EU_ARTICLES_READ = frozenset(
    {"3", "4", "4a", "5", "6", "7", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18"}
    | {"19", "20", "26", "27", "43", "47", "48", "49", "50", "51", "53", "55", "72", "73"}
    | {"99", "113"}
)
EU_ANNEXES_READ = frozenset({"iii", "iv", "xiv"})
EU_ID = re.compile(r"eu-ai-act\.(?:art-(?P<art>\d{1,3}[a-z]?)|annex-(?P<annex>[ivx]+))")
KNOWN_SOURCES = {
    "catalog_ownership",
    "audit_chain",
    "hitl_decisions",
    "evaluation_results",
    "cost_attribution",
}


def _framework(framework_id: str):  # type: ignore[no-untyped-def]
    return next(
        (f for f in load_library().frameworks if f.framework.framework_id.root == framework_id),
        None,
    )


def test_eu_ai_act_ships_with_ids_read_from_the_source() -> None:
    eu = _framework("eu_ai_act")
    assert eu is not None
    assert len(eu.controls) == 30
    for m in eu.controls:
        match = EU_ID.fullmatch(m.control.control_id)
        assert match, m.control.control_id
        if match.group("art"):
            assert match.group("art") in EU_ARTICLES_READ, m.control.control_id
        else:
            assert match.group("annex") in EU_ANNEXES_READ, m.control.control_id


def test_eu_ai_act_version_names_the_amending_act_and_the_consolidation() -> None:
    eu = _framework("eu_ai_act")
    assert eu is not None
    version = eu.framework.framework_version
    assert "2024/1689" in version and "2026/1744" in version and "2026-07-27" in version
    for m in eu.controls:
        assert m.control.source_retrieved == "2026-12-19"
        assert m.control.framework_version == version


def test_iso_42001_is_open_and_absent() -> None:
    # No official preview could be read on 2026-12-19 (ISO OBP, ISO catalogue and the IEC preview
    # all refused automated reads), so no identifier is written from memory.
    assert not (LIBRARY_DIR / "iso_42001.yaml").exists()
    assert _framework("iso_42001") is None
    assert not [c for c in load_library().control_ids() if c.startswith("iso42001")]


def test_rows_are_honest_about_paths_and_sources() -> None:
    eu = _framework("eu_ai_act")
    assert eu is not None
    for m in eu.controls:
        paths = [p.root for p in m.mapping.repo_paths]
        if m.mapping.support_status.root in PATH_REQUIRED_STATUSES:
            assert paths, m.control.control_id
            assert any("/tests/" in p for p in paths), f"{m.control.control_id} cites no test"
        for p in paths:
            assert (REPO_ROOT / p).exists(), p
        assert {s.root for s in m.mapping.evidence_sources.root} <= KNOWN_SOURCES


def test_labels_are_short_and_the_file_makes_no_claim() -> None:
    eu = _framework("eu_ai_act")
    assert eu is not None
    for m in eu.controls:
        assert len(m.control.title) <= MAX_LABEL_LENGTH
    text = EU_FILE.read_text(encoding="utf-8")
    assert scan_for_claims(text) == []
    assert text.count("Licence:") == 1
    lowered = text.lower()
    for word in ("compliant", "certified", "meets the regulation."):
        assert word not in lowered
