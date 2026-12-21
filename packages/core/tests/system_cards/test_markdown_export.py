"""PRP-131 item 3: the markdown export carries the disclaimer and cannot be injected into."""

from __future__ import annotations

from neurosphere_core.cards import CARD_TEMPLATE_VERSION, DISCLAIMER, render_markdown

from .cards_world import AGENT, DOMAIN_A, VERSION, VIEWER, add_risk, add_safety, build_world


async def _markdown(world: object, subject: str = VERSION) -> str:
    built = await world.builder.build_with_context(VIEWER, DOMAIN_A, subject)  # type: ignore[attr-defined]
    assert built is not None
    return render_markdown(
        built.card, template_version=built.template_version, safety_records=built.safety_records
    )


async def test_the_export_carries_the_disclaimer_hash_and_sources() -> None:
    world = await build_world()
    await add_risk(world)
    record = await add_safety(world)
    text = await _markdown(world)
    assert text.count(DISCLAIMER) == 2  # the quote under the title and the closing line
    assert f"Template version: {CARD_TEMPLATE_VERSION}" in text
    assert "Export SHA-256: " in text
    assert "| Latest safety evaluation record |" in text
    assert record.recorded_by.root in text and "2026-11-20T10:00:00Z" in text
    assert "| Critical | High | Medium | Low | Info |" in text
    assert "not reported" in text  # the unknown counts


async def test_not_recorded_rows_say_so() -> None:
    world = await build_world()
    text = await _markdown(world)
    assert "| Latest safety evaluation record | not recorded | not recorded |" in text
    assert text.rstrip().endswith(f"_{DISCLAIMER}_")
    assert "## Safety evaluation records\n\nnot recorded" in text


async def test_customer_authored_text_is_marked_and_cannot_break_the_table() -> None:
    world = await build_world()
    await add_risk(world, intended_use="line one\nline two | extra <b>bold</b> [link](x) `code`")
    text = await _markdown(world)
    row = next(line for line in text.splitlines() if line.startswith("| Intended use |"))
    assert "(customer-authored)" in row
    assert "\n" not in row.removeprefix("| ")
    for raw in ("<b>", "[link]", "`code`"):
        assert raw not in row
    assert row.count("|") == 4  # only the three cell separators plus the leading bar
    assert text.count("| Intended use |") == 1


async def test_an_agent_card_markdown_names_the_resolved_version() -> None:
    world = await build_world()
    text = await _markdown(world, AGENT)
    assert "resolved from the agent&#39;s current version" in text or "current version" in text
    assert VERSION in text
