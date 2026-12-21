"""Providers for the chargeback routes (PRP-134 item 2).

* :func:`get_max_entries` -- ``NS_CHARGEBACK_MAX_ENTRIES`` (default 50 000), read per request so a
  test can change it. An invalid value falls back to the default.
* :func:`get_optional_aggregates` -- ``app.state.aggregate_reader`` or ``None``; the by-agent table
  then says it is unavailable and the rest of the answer is unaffected.

The ledger store and the clock come from :mod:`neurosphere_api.finops.dependencies`.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Final

from fastapi import Request
from neurosphere_core.aggregates import AggregateReader
from neurosphere_core.finops.chargeback import DEFAULT_MAX_ENTRIES
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["MAX_ENTRIES_CEILING", "get_max_entries", "get_optional_aggregates"]

MAX_ENTRIES_CEILING: Final = 500_000


class _ChargebackSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NS_CHARGEBACK_", extra="ignore", frozen=True)

    max_entries: int = DEFAULT_MAX_ENTRIES


def get_max_entries() -> int:
    try:
        value = _ChargebackSettings().max_entries
    except ValidationError:
        return DEFAULT_MAX_ENTRIES
    return value if 1 <= value <= MAX_ENTRIES_CEILING else DEFAULT_MAX_ENTRIES


def get_optional_aggregates(request: Request) -> AggregateReader | None:
    reader = getattr(request.app.state, "aggregate_reader", None)
    return reader if isinstance(reader, AggregateReader) else None
