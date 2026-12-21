"""PRP-131 item 3: no rendered string says safe, compliant or certified (except the disclaimer)."""

from __future__ import annotations

import re

from neurosphere_core.cards import AGENT_FIELDS, DISCLAIMER, MODEL_FIELDS, render_markdown

from .cards_world import (
    AGENT,
    DEPLOYMENT,
    DOMAIN_A,
    VERSION,
    VIEWER,
    add_risk,
    add_safety,
    build_world,
    evaluation_result,
)

BANNED = re.compile(
    r"\b(safe|safely|unsafe|compliant|non-compliant|certified|certification|approved as|"
    r"guarantee[sd]?|secure|trusted)\b",
    re.IGNORECASE,
)
# The approval state is a recorded value ("approved"), not a verdict; the word list above does not
# contain it. The disclaimer is the only sentence that names the words it denies.


def _strings(card, markdown: str) -> list[str]:  # type: ignore[no-untyped-def]
    out = [markdown]
    for field in card.fields:
        out += [field.field_id, field.value or "", field.source_kind]
        out.append("" if field.source_ref is None else field.source_ref.root)
    return [s.replace(DISCLAIMER, "") for s in out]


async def test_no_rendered_string_carries_a_verdict_word() -> None:
    world = await build_world()
    await add_risk(world)
    await add_safety(world, passed=True)
    await world.evaluations.put_result(evaluation_result())
    for subject in (VERSION, AGENT, DEPLOYMENT):
        built = await world.builder.build_with_context(VIEWER, DOMAIN_A, subject)
        assert built is not None
        markdown = render_markdown(
            built.card, template_version=built.template_version, safety_records=built.safety_records
        )
        for text in _strings(built.card, markdown):
            assert BANNED.search(text) is None, BANNED.search(text)


def test_the_field_labels_and_the_disclaimer_are_clean() -> None:
    for spec in (*AGENT_FIELDS, *MODEL_FIELDS):
        assert BANNED.search(spec.label) is None
        assert BANNED.search(spec.field_id) is None
    assert "does not assess, certify or guarantee" in DISCLAIMER
    assert DISCLAIMER.startswith("This card lists recorded facts.")
