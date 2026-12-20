"""PRP-128 item 4: the tier-to-controls table."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from neurosphere_core.compliance import load_library, scan_for_claims
from neurosphere_core.compliance.tier_map import (
    STATEMENT,
    TIER_MAP_FILE,
    TierMapLoadError,
    controls_for,
    load_tier_map,
)

from .helpers import REPO_ROOT

RISK_TIER_SCHEMA = REPO_ROOT / "packages/contracts/schemas/risk/v1/risk-tier.schema.json"
# EU AI Act risk-category terms read from the consolidated text on 2026-12-19, keyed by the
# contract token they support. "limited" and "minimal" have no such term in the source.
SOURCE_TERMS = {"prohibited": "Prohibited AI practices", "high": "High-risk AI systems"}

VALID = """\
statement: >-
  Controls a customer may review for a system it has recorded at this tier; not an obligation or
  a determination.
tables:
  - framework_id: eu_ai_act
    source_url: https://example.com/eu
    source_retrieved: "2026-12-19"
    tiers:
      - tier: high
        source_term: High-risk AI systems
        controls: [eu-ai-act.art-9]
"""


def _contract_tiers() -> set[str]:
    schema = json.loads(RISK_TIER_SCHEMA.read_text(encoding="utf-8"))
    return set(schema["properties"]["tier"]["enum"])


def test_the_shipped_table_loads_against_the_library() -> None:
    table = load_tier_map(load_library())
    assert table.statement == STATEMENT
    assert table.frameworks() == ("eu_ai_act",)
    assert controls_for("eu_ai_act", "prohibited") == ("eu-ai-act.art-5",)
    high = controls_for("eu_ai_act", "high")
    assert len(high) == 23 and "eu-ai-act.art-27" in high
    assert controls_for("eu_ai_act", "limited") == ()
    assert controls_for("nist_ai_rmf", "high") == ()
    assert controls_for("iso_42001", "high") == ()


def test_rows_exist_only_for_contract_tokens_the_source_names() -> None:
    table = load_tier_map(load_library())
    tokens = {r.tier for r in table.rows}
    assert tokens <= _contract_tiers()
    assert tokens == set(SOURCE_TERMS)
    for row in table.rows:
        assert row.source_term == SOURCE_TERMS[row.tier]
    # Contract tokens with no source term are reported, not written (PRP-110 follow-up).
    assert _contract_tiers() - tokens == {"limited", "minimal", "not_determined"}


def test_the_header_says_it_is_not_an_obligation() -> None:
    text = TIER_MAP_FILE.read_text(encoding="utf-8")
    header = "\n".join(ln for ln in text.splitlines() if ln.startswith("#"))
    flat = " ".join(header.replace("#", " ").split()).lower()
    assert "controls a customer may review for a system it has recorded at this tier" in flat
    assert "not an obligation or a determination" in flat
    assert scan_for_claims(text) == []


def test_no_label_or_term_reads_as_an_obligation() -> None:
    library = load_library()
    for row in load_tier_map(library).rows:
        for cid in row.control_ids:
            mapped = library.control(cid)
            assert mapped is not None
            label = mapped.control.title
            assert not re.search(r"\b(requir\w*|applies|must)\b", label, re.I), label


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "tier_obligations.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_valid_minimal_table_loads(tmp_path: Path) -> None:
    table = load_tier_map(load_library(), _write(tmp_path, VALID))
    assert table.controls_for("eu_ai_act", "high") == ("eu-ai-act.art-9",)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("[eu-ai-act.art-9]", "[eu-ai-act.art-999]", "unknown control id"),
        ("[eu-ai-act.art-9]", "[nist-ai-rmf.govern-1]", "belongs to another framework"),
        ("framework_id: eu_ai_act", "framework_id: iso_42001", "unknown framework id"),
        ("source_term: High-risk AI systems", "source_term: Certified systems", "makes a claim"),
        ("source_term: High-risk AI systems", "source_term: Systems required", "obligation"),
        ("not an obligation or", "an obligation or", "fixed sentence"),
    ],
)
def test_a_bad_table_fails_to_load(tmp_path: Path, old: str, new: str, message: str) -> None:
    assert old in VALID
    with pytest.raises(TierMapLoadError, match=message):
        load_tier_map(load_library(), _write(tmp_path, VALID.replace(old, new)))


def test_a_repeated_tier_fails(tmp_path: Path) -> None:
    text = VALID + (
        "      - tier: high\n"
        "        source_term: High-risk AI systems\n"
        "        controls: [eu-ai-act.art-14]\n"
    )
    with pytest.raises(TierMapLoadError, match="tier listed twice"):
        load_tier_map(load_library(), _write(tmp_path, text))
