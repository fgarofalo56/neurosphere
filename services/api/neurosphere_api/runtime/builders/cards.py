"""Cards and safety records builder (PRP-131 item 4): ``app.state.safety_evaluations`` and
``app.state.card_builder``.

Components ``safety_evaluations`` and ``cards`` are OPTIONAL and never block readiness unless
misconfigured:

1. ``NS_CARDS_*`` invalid -> both ``failed`` ``cards_settings_invalid``.
2. ``NS_CARDS_ENABLED=false`` -> both ``disabled`` (``setting_off``). The record list answers 200
   ``available: false``; the record writes and the card routes answer 503 with the reason code.
3. ``NS_CARDS_BACKEND=memory`` outside ``NS_ENV=local`` -> both ``failed``
   ``cards_memory_not_local``.
4. No catalog repository -> both ``disabled`` (``catalog_unavailable``): a card and a record both
   start from a subject read through the catalog. No audit repository -> ``safety_evaluations``
   ``disabled`` (``audit_unavailable``); the cards still build, without the safety source.
5. Store: ``ctx.overrides.backend("safety_store")`` (tests), else ``memory`` (local only), else
   Cosmos on the shared database (container ``safety_evaluation_records`` from the stores
   registry; builders never create containers). Cosmos absent under ``NS_ENV=local`` falls back to
   memory; elsewhere ``safety_evaluations`` is ``disabled`` with the port's reason code and the
   rest of the app boots.

The card builder reads the planes already on ``app.state`` (catalog, evaluation store, risk
register, governance policy violations); a plane that is absent makes its fields ``not_recorded``.
Every read is made with the caller's scope at request time.

Settings: ``NS_CARDS_ENABLED`` (default true), ``NS_CARDS_BACKEND`` (``cosmos`` default,
``memory`` under ``NS_ENV=local`` only).
"""

from __future__ import annotations

import logging
from typing import Final, Literal

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    AUDIT_REPOSITORY,
    CATALOG_REPOSITORY,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)

__all__ = ["BUILDER", "COMPONENTS", "CardsSettings", "build"]

COMPONENTS: Final = ("safety_evaluations", "cards")
_SAFETY: Final = "safety_evaluations"
_CARDS: Final = "cards"
_log = logging.getLogger("neurosphere_api.runtime")


class CardsSettings(BaseSettings):
    """``NS_CARDS_*`` (see the module docstring)."""

    model_config = SettingsConfigDict(
        env_prefix="NS_CARDS_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = True
    backend: Literal["cosmos", "memory"] = "cosmos"


def _store(ctx: BuildContext, settings: CardsSettings) -> object:
    from neurosphere_core.evaluation.safety import InMemorySafetyEvaluationStore

    override = ctx.overrides.backend("safety_store")
    if override is not None:
        return override
    if settings.backend == "memory":
        return InMemorySafetyEvaluationStore()
    try:
        database = ctx.port(ApiPortName.cosmos_database)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return InMemorySafetyEvaluationStore()
    from neurosphere_core.evaluation.safety.cosmos_store import safety_store_on_database

    return safety_store_on_database(database)


def _off(ctx: BuildContext, reason: str, *, safety_only: bool = False) -> None:
    from neurosphere_api.cards import configure_cards
    from neurosphere_api.evaluation.safety import configure_safety_records

    configure_safety_records(ctx.app, None, reason)
    ctx.disabled(_SAFETY)
    _log.warning("component %s disabled: %s", _SAFETY, reason)
    if not safety_only:
        configure_cards(ctx.app, None, reason)
        ctx.disabled(_CARDS)
        _log.warning("component %s disabled: %s", _CARDS, reason)


def build(ctx: BuildContext) -> None:
    # Local imports keep the card and safety modules out of import time for every other builder.
    from neurosphere_core.audit import AuditRepository
    from neurosphere_core.cards import CardBuilder, CardSources
    from neurosphere_core.evaluation.safety import SafetyEvaluationStore, SafetyRecordService
    from neurosphere_core.evaluation.store import EvaluationStore

    from neurosphere_api.cards import configure_cards
    from neurosphere_api.evaluation.safety import catalog_subject_lookup, configure_safety_records
    from neurosphere_api.governance.policy import STATE_ATTRIBUTE as POLICY_ATTRIBUTE
    from neurosphere_api.governance.policy import GovernancePolicyPlane
    from neurosphere_api.risk import STATE_ATTRIBUTE as RISK_ATTRIBUTE
    from neurosphere_api.risk import RiskPlane

    configure_safety_records(ctx.app, None, "safety_records_unconfigured")
    configure_cards(ctx.app, None, "cards_unconfigured")
    try:
        settings = CardsSettings()
    except ValidationError:
        configure_safety_records(ctx.app, None, "cards_settings_invalid")
        configure_cards(ctx.app, None, "cards_settings_invalid")
        ctx.failed(_SAFETY, "cards_settings_invalid")
        ctx.failed(_CARDS, "cards_settings_invalid")
        return
    if not settings.enabled:
        _off(ctx, "setting_off")
        return
    if settings.backend == "memory" and ctx.settings.env != "local":
        configure_safety_records(ctx.app, None, "cards_memory_not_local")
        configure_cards(ctx.app, None, "cards_memory_not_local")
        ctx.failed(_SAFETY, "cards_memory_not_local")
        ctx.failed(_CARDS, "cards_memory_not_local")
        return
    catalog = ctx.maybe_shared(CATALOG_REPOSITORY)
    if catalog is None:
        _off(ctx, "catalog_unavailable")
        return

    state = ctx.app.state
    evaluations = getattr(state, "evaluation_store", None)
    evaluations = evaluations if isinstance(evaluations, EvaluationStore) else None
    reader = None
    audit = ctx.maybe_shared(AUDIT_REPOSITORY)
    if not isinstance(audit, AuditRepository):
        _off(ctx, "audit_unavailable", safety_only=True)
    else:
        try:
            store = _store(ctx, settings)
        except ComponentUnavailableError as exc:
            _off(ctx, exc.reason, safety_only=True)
        else:
            if not isinstance(store, SafetyEvaluationStore):
                _off(ctx, "safety_store_invalid", safety_only=True)
            else:
                service = SafetyRecordService(
                    store, audit, catalog_subject_lookup(catalog), evaluations
                )
                configure_safety_records(ctx.app, service, None)
                reader = service.reader
                ctx.ok(_SAFETY)

    plane = getattr(state, POLICY_ATTRIBUTE, None)
    risk = getattr(state, RISK_ATTRIBUTE, None)
    sources = CardSources(
        catalog=catalog,  # type: ignore[arg-type]  # the shared CatalogRepository
        evaluations=evaluations,
        safety=reader,
        violations=plane.violations if isinstance(plane, GovernancePolicyPlane) else None,
        risk=risk.reader if isinstance(risk, RiskPlane) else None,
    )
    configure_cards(ctx.app, CardBuilder(sources), None)
    ctx.ok(_CARDS)


BUILDER: Final = BuilderSpec("cards", COMPONENTS, build)
