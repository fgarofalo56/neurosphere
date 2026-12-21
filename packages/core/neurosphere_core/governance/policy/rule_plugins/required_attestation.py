"""Plugin for the ``required_attestation`` rule kind (PRP-130 item 3): ``build(ctx)``.

Builds the attestation stores from ``ctx.cosmos_client`` (database ``NS_STORE_DATABASE``, default
``neurosphere``). With no client (memory backend, or Cosmos not configured) it returns ``None``
and the registry reports the kind as ``evaluator_unavailable``. The Azure-backed store is imported
inside ``build`` so importing this module never pulls in the SDK.
"""

from __future__ import annotations

import os
from typing import Any, Final

from neurosphere_core.catalog.attestation.rule import RequiredAttestationEvaluator
from neurosphere_core.governance.policy.rules.base import RuleBuildContext, RuleEvaluator

__all__ = ["build"]

_DATABASE_ENV: Final = "NS_STORE_DATABASE"
_DEFAULT_DATABASE: Final = "neurosphere"


def build(ctx: RuleBuildContext) -> RuleEvaluator | None:
    client: Any = ctx.cosmos_client
    if client is None:
        return None
    from neurosphere_core.catalog.attestation.cosmos_store import attestation_stores_on_database

    database = os.environ.get(_DATABASE_ENV, "").strip() or _DEFAULT_DATABASE
    stores = attestation_stores_on_database(client.get_database_client(database))
    return RequiredAttestationEvaluator(ctx.catalog, stores)
