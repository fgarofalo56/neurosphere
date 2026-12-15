"""Tests for scripts/connector_estate_check.py (PRP-117 item 5).

Synthetic descriptors and tmp paths only, so nothing here depends on the real packages' status.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "connector_estate_check", ROOT / "scripts" / "connector_estate_check.py"
)
assert _SPEC is not None and _SPEC.loader is not None
chk = importlib.util.module_from_spec(_SPEC)
sys.modules["connector_estate_check"] = chk
_SPEC.loader.exec_module(chk)


def scaffold(kind: str = "demo_kind", package_dir: str = "demo-kind") -> ConnectorDescriptor:
    return not_built_descriptor(
        kind=kind, display_name="Demo | kind", package_dir=package_dir, owner_prp="PRP-0"
    )


def built(kind: str = "demo_kind", package_dir: str = "demo-kind") -> ConnectorDescriptor:
    return replace(
        scaffold(kind, package_dir),
        status="built",
        not_built_reason=None,
        allowed_hosts=("api.example.com",),
    )


def complete_text() -> str:
    parts = ["# Verification: demo-kind", "", "Intro text."]
    for heading in chk.REQUIRED_HEADINGS:
        parts += ["", f"## {heading}", "", "<!-- guidance -->", "", f"Checked {heading}: unknown."]
    return "\n".join(parts) + "\n"


def write_file(root: Path, descriptor: ConnectorDescriptor, text: str) -> None:
    path = root / descriptor.verification_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_not_built_passes_without_a_file(tmp_path: Path) -> None:
    assert chk.check_verification([scaffold()], tmp_path) == []


def test_built_without_a_file_fails_naming_the_package(tmp_path: Path) -> None:
    problems = chk.check_verification([built()], tmp_path)
    assert len(problems) == 1
    assert "demo-kind" in problems[0]
    assert "missing" in problems[0]


def test_built_and_complete_passes(tmp_path: Path) -> None:
    d = built()
    write_file(tmp_path, d, complete_text())
    assert chk.check_verification([d], tmp_path) == []


def test_missing_heading_fails_naming_the_heading(tmp_path: Path) -> None:
    d = built()
    text = complete_text().replace("## Rate limits", "## Something else")
    write_file(tmp_path, d, text)
    problems = chk.check_verification([d], tmp_path)
    assert problems == ["demo-kind: missing required heading 'Rate limits'"]


def test_empty_section_fails(tmp_path: Path) -> None:
    d = built()
    text = complete_text().replace("Checked Fields used: unknown.", "")
    write_file(tmp_path, d, text)
    assert chk.check_verification([d], tmp_path) == ["demo-kind: section 'Fields used' is empty"]


def test_comment_only_section_counts_as_empty(tmp_path: Path) -> None:
    d = built()
    text = complete_text().replace("Checked Fields used: unknown.", "<!-- only a comment -->")
    write_file(tmp_path, d, text)
    assert chk.check_verification([d], tmp_path) == ["demo-kind: section 'Fields used' is empty"]


def test_placeholder_left_in_fails(tmp_path: Path) -> None:
    d = built()
    text = complete_text().replace(
        "Checked Fixtures recorded: unknown.", f"{chk.PLACEHOLDER}: list the fixtures."
    )
    write_file(tmp_path, d, text)
    problems = chk.check_verification([d], tmp_path)
    assert len(problems) == 1
    assert "Fixtures recorded" in problems[0]
    assert "placeholder" in problems[0]


def test_the_shipped_template_itself_fails_the_gate(tmp_path: Path) -> None:
    d = built()
    write_file(tmp_path, d, (ROOT / "docs/connectors/verification/_TEMPLATE.md").read_text("utf-8"))
    problems = chk.check_verification([d], tmp_path)
    assert len(problems) == len(chk.REQUIRED_HEADINGS)
    assert all("placeholder" in p for p in problems)


def test_template_has_every_required_heading() -> None:
    sections = chk._sections(
        (ROOT / "docs/connectors/verification/_TEMPLATE.md").read_text("utf-8")
    )
    assert list(chk.REQUIRED_HEADINGS) == [h for h in sections if h in chk.REQUIRED_HEADINGS]
    assert set(chk.REQUIRED_HEADINGS) <= set(sections)


def test_real_descriptors_pass_the_verification_gate() -> None:
    # The freshness of the generated page is deliberately not asserted here (--check does that).
    descriptors = chk.discover()
    assert descriptors
    assert chk.check_verification(descriptors, ROOT) == []


def test_render_is_deterministic_and_order_independent(tmp_path: Path) -> None:
    a, b = scaffold("zeta_kind", "zeta-kind"), scaffold("alpha_kind", "alpha-kind")
    first = chk.render_page([a, b], tmp_path)
    assert first == chk.render_page([b, a], tmp_path)
    assert first == chk.render_page([a, b], tmp_path)
    assert "\r" not in first
    assert first.endswith("\n")
    assert first.index("alpha_kind") < first.index("zeta_kind")


def test_render_claims_nothing_for_not_built(tmp_path: Path) -> None:
    page = chk.render_page([scaffold()], tmp_path)
    row = next(line for line in page.splitlines() if line.startswith("| demo_kind"))
    assert "not_built" in row
    assert "none (not built)" in row
    assert "commercial" not in row
    assert "Demo \\| kind" in row


def test_render_links_a_built_connector_only_when_the_file_exists(tmp_path: Path) -> None:
    d = built()
    assert "missing" in chk.render_page([d], tmp_path)
    write_file(tmp_path, d, complete_text())
    page = chk.render_page([d], tmp_path)
    assert "[demo-kind.md](verification/demo-kind.md)" in page
    assert "`api.example.com`" in page


def test_stale_page_fails_the_freshness_check_only(tmp_path: Path) -> None:
    d = scaffold()
    assert chk.check_fresh([d], tmp_path)  # page missing
    page = tmp_path / chk.PAGE
    page.parent.mkdir(parents=True)
    page.write_bytes(chk.render_page([d], tmp_path).encode("utf-8"))
    assert chk.check_fresh([d], tmp_path) == []
    page.write_text("old\n", encoding="utf-8")
    assert chk.check_fresh([d], tmp_path)
    assert chk.check_verification([d], tmp_path) == []


def test_main_exits_one_on_a_problem_and_zero_when_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    d = built()
    monkeypatch.setattr(chk, "ROOT", tmp_path)
    monkeypatch.setattr(chk, "discover", lambda: [d])
    assert chk.main(["--check"]) == 1
    assert "demo-kind" in capsys.readouterr().out
    write_file(tmp_path, d, complete_text())
    assert chk.main(["--write"]) == 0
    assert chk.main([]) == 0


def test_main_refuses_an_empty_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chk, "discover", lambda: [])
    assert chk.main(["--write"]) == 2
