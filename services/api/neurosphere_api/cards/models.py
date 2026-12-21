"""Wire models of the card routes (PRP-131 item 4).

``CardView`` IS a ``SystemCard`` (every field with ``source_kind`` and ``source_ref``) plus what
the page shows beside it: the field labels, which fields hold customer-authored text, the template
version, the recorded-not-assessed line and the safety records the reader may see. The
``export_sha256`` covers the card document only (fields, subject, template version, scope note);
``generated_at`` is not part of it, so identical facts give identical hashes.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from neurosphere_contracts.risk.v1.system_card import SystemCard
from neurosphere_core.cards import CUSTOMER_AUTHORED, DISCLAIMER, BuiltCard, fields_for

__all__ = ["CardView", "card_view"]


class CardView(SystemCard):
    template_version: str
    disclaimer: str
    labels: dict[str, str]
    customer_authored: list[str]
    safety_records: list[SafetyEvaluationRecord]
    safety_truncated: bool


def card_view(built: BuiltCard) -> CardView:
    labels = {s.field_id: s.label for s in fields_for(built.card.card_kind)}
    return CardView(
        **built.card.model_dump(),
        template_version=built.template_version,
        disclaimer=DISCLAIMER,
        labels={f.field_id: labels.get(f.field_id, f.field_id) for f in built.card.fields},
        customer_authored=sorted(CUSTOMER_AUTHORED),
        safety_records=list(built.safety_records),
        safety_truncated=built.safety_truncated,
    )
