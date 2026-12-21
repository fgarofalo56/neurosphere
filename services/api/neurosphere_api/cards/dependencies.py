"""``app.state.card_builder``: the installed card builder (PRP-131).

Set by ``runtime/builders/cards.py``.
"""

from typing import Final

from fastapi import FastAPI, Request
from neurosphere_core.cards import CardBuilder
from neurosphere_core.errors import DependencyTransientError

__all__ = [
    "OFF_REASON_ATTRIBUTE",
    "STATE_ATTRIBUTE",
    "configure_cards",
    "require_builder",
]

STATE_ATTRIBUTE: Final = "card_builder"
OFF_REASON_ATTRIBUTE: Final = "card_builder_off_reason"
UNCONFIGURED: Final = "cards_unconfigured"


def configure_cards(app: FastAPI, builder: CardBuilder | None, reason: str | None) -> None:
    setattr(app.state, STATE_ATTRIBUTE, builder)
    setattr(app.state, OFF_REASON_ATTRIBUTE, reason)


def require_builder(request: Request) -> CardBuilder:
    found = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(found, CardBuilder):
        reason = getattr(request.app.state, OFF_REASON_ATTRIBUTE, None)
        raise DependencyTransientError(
            "cards are not configured",
            reason=reason if isinstance(reason, str) and reason else UNCONFIGURED,
        )
    return found
