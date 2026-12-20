"""campaign_evidence: ids and counts, no names, no verdict (PRP-130 criterion 8)."""

from __future__ import annotations

import json

from neurosphere_core.catalog.attestation import campaign_evidence, plan_campaign
from neurosphere_core.compliance.claims import scan_for_claims

from .attestation_basics import NOW, agent, campaign, person_owner


def test_evidence_counts_ids_and_a_digest_without_titles_or_verdicts() -> None:
    c = campaign(title="Owner Jane Roe quarterly review")
    items = plan_campaign(c, [agent("a1", (person_owner("o", "1"),)), agent("a2", ())], cycle=1)
    evidence = campaign_evidence(c, items, generated_at=NOW)
    text = json.dumps(evidence, sort_keys=True)
    assert evidence["counts"] == {"pending": 2, "attested": 0, "overdue": 0, "waived": 0}
    assert evidence["total"] == 2 and evidence["truncated"] is False
    assert evidence["sha256"].startswith("sha256:")
    assert "Jane" not in text and "title" not in evidence
    assert scan_for_claims(text) == []
    assert campaign_evidence(c, list(reversed(items)), generated_at=NOW) == evidence
