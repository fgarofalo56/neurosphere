"""Markdown export of a card (PRP-131 item 3).

The export lists the same rows as the JSON card, then the safety records the reader may see, and
always carries the :data:`~neurosphere_core.cards.fields.DISCLAIMER` line. Values are single-line
text with the table and HTML control characters escaped, so a customer-authored description cannot
inject a row, a link or markup into the document.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from neurosphere_contracts.risk.v1.system_card import SystemCard

from neurosphere_core.cards.fields import CUSTOMER_AUTHORED, DISCLAIMER, fields_for
from neurosphere_core.cards.sources import NOT_REPORTED, root

__all__ = ["render_markdown"]

_WHITESPACE = re.compile(r"\s+")
_NOT_RECORDED = "not recorded"


def _cell(text: str) -> str:
    one_line = _WHITESPACE.sub(" ", text).strip()
    for raw, safe in (
        ("&", "&amp;"),
        ("<", "&lt;"),
        (">", "&gt;"),
        ("|", "&#124;"),
        ("`", "&#96;"),
        ("[", "&#91;"),
        ("]", "&#93;"),
    ):
        one_line = one_line.replace(raw, safe)
    return one_line


def _count(value: object) -> str:
    return NOT_REPORTED if value is None else str(root(value))


def render_markdown(
    card: SystemCard,
    *,
    template_version: str,
    safety_records: Sequence[SafetyEvaluationRecord] = (),
) -> str:
    labels = {s.field_id: s.label for s in fields_for(card.card_kind)}
    lines = [
        f"# {'Agent' if card.card_kind == 'agent_card' else 'Model'} card",
        "",
        f"> {DISCLAIMER}",
        "",
        f"Subject: {_cell(card.subject_id)}",
        f"Generated: {card.generated_at.root}",
        f"Template version: {_cell(template_version)}",
        f"Export SHA-256: {card.export_sha256}",
    ]
    if card.scope_note is not None:
        lines.append(f"Scope note: {_cell(card.scope_note.root)}")
    lines += ["", "## Fields", "", "| Field | Value | Source |", "| --- | --- | --- |"]
    for field in card.fields:
        label = labels.get(field.field_id, field.field_id.replace("_", " "))
        if field.value is None:
            value, source = _NOT_RECORDED, _NOT_RECORDED
        else:
            value = _cell(field.value)
            ref = "" if field.source_ref is None else f": {_cell(root(field.source_ref))}"
            source = f"{field.source_kind}{ref}"
            if field.field_id in CUSTOMER_AUTHORED:
                value += " (customer-authored)"
        lines.append(f"| {_cell(label)} | {value} | {source} |")
    lines += ["", "## Safety evaluation records", ""]
    if not safety_records:
        lines.append(_NOT_RECORDED)
    else:
        lines += [
            "| Recorded by | Performed | Method | Dataset "
            "| Critical | High | Medium | Low | Info |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for record in safety_records:
            c = record.findings_by_severity
            dataset = (
                NOT_REPORTED
                if record.dataset is None
                else f"{record.dataset.dataset_id.root}@{record.dataset.dataset_version.root}"
            )
            lines.append(
                "| "
                + " | ".join(
                    _cell(x)
                    for x in (
                        record.recorded_by.root,
                        record.performed_at.root,
                        record.method,
                        dataset,
                        _count(c.critical),
                        _count(c.high),
                        _count(c.medium),
                        _count(c.low),
                        _count(c.info),
                    )
                )
                + " |"
            )
    lines += ["", f"_{DISCLAIMER}_", ""]
    return "\n".join(lines)
