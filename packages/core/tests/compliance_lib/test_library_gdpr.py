"""PRP-81 item 2: the GDPR library file."""

from __future__ import annotations

import json
import re

from neurosphere_core.compliance import load_library, scan_for_claims
from neurosphere_core.compliance.loader import LIBRARY_DIR
from neurosphere_core.compliance.models import PATH_REQUIRED_STATUSES

from .helpers import REPO_ROOT

FILE = LIBRARY_DIR / "gdpr.yaml"
# Articles PRP-83 relies on (PRP-81 "Interfaces provided"); all are included.
PRP_83_ARTICLES = (5, 17, 25, 30, 32, 44, 45, 46, 47, 48, 49)


def _gdpr():  # type: ignore[no-untyped-def]
    return next(f for f in load_library().frameworks if f.framework.framework_id.root == "gdpr")


def test_ids_are_article_numbers_in_the_regulation_1_to_99() -> None:
    # The Official Journal text (CELLAR celex/32016R0679, read 2026-12-17) has articles 1 to 99.
    for m in _gdpr().controls:
        match = re.fullmatch(r"gdpr\.art-(\d{1,2})", m.control.control_id)
        assert match, m.control.control_id
        assert 1 <= int(match.group(1)) <= 99


def test_prp_83_articles_are_present() -> None:
    ids = {m.control.control_id for m in _gdpr().controls}
    assert {f"gdpr.art-{n}" for n in PRP_83_ARTICLES} <= ids


def test_rows_prp_83_will_satisfy_are_planned_or_have_paths() -> None:
    by_id = {m.control.control_id: m for m in _gdpr().controls}
    # PRP-83 moved 5 (storage limits), 17 (erasure) and 44 (transfer principle, residency) to
    # designed with paths; 30, 45 and 46 have no repository evidence and stay planned.
    for n in (5, 17, 44):
        assert by_id[f"gdpr.art-{n}"].mapping.support_status.root == "designed"
        assert by_id[f"gdpr.art-{n}"].mapping.repo_paths
    for n in (30, 45, 46):
        assert by_id[f"gdpr.art-{n}"].mapping.support_status.root == "planned"


def test_statuses_are_honest_about_paths() -> None:
    for m in _gdpr().controls:
        paths = [p.root for p in m.mapping.repo_paths]
        if m.mapping.support_status.root in PATH_REQUIRED_STATUSES:
            assert paths, m.control.control_id
        for p in paths:
            assert (REPO_ROOT / p).exists(), p


def test_evidence_sources_name_only_known_sources() -> None:
    for m in _gdpr().controls:
        assert {s.root for s in m.mapping.evidence_sources.root} <= {
            "catalog_ownership",
            "audit_chain",
            "hitl_decisions",
            "evaluation_results",
            "cost_attribution",
        }


def test_no_claim_and_no_standard_text_in_the_file() -> None:
    text = FILE.read_text(encoding="utf-8")
    assert scan_for_claims(text) == []
    for m in _gdpr().controls:
        assert "adequate" not in m.control.title.lower()
    assert json.dumps(text).count("Licence:") == 1
