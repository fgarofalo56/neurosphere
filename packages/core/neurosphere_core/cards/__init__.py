"""Agent and model cards generated from recorded facts (PRP-131).

``CardBuilder.build(scope, domain, subject_id)`` returns a ``SystemCard``: one row per catalogued
field, each with its source or ``not_recorded``. Nothing is stored and nothing is asserted: a card
lists what the platform holds and states no verdict.
"""

from neurosphere_core.cards.builder import BuiltCard, CardBuilder
from neurosphere_core.cards.fields import (
    AGENT_FIELDS,
    CARD_TEMPLATE_VERSION,
    CUSTOMER_AUTHORED,
    DISCLAIMER,
    MODEL_FIELDS,
    SCOPE_LIMITED,
    FieldSpec,
    fields_for,
)
from neurosphere_core.cards.markdown import render_markdown
from neurosphere_core.cards.sources import CardSources

__all__ = [
    "AGENT_FIELDS",
    "CARD_TEMPLATE_VERSION",
    "CUSTOMER_AUTHORED",
    "DISCLAIMER",
    "MODEL_FIELDS",
    "SCOPE_LIMITED",
    "BuiltCard",
    "CardBuilder",
    "CardSources",
    "FieldSpec",
    "fields_for",
    "render_markdown",
]
