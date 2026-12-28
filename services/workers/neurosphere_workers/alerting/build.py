"""The ``alerting`` role builder (PRP-132 item 3): ``BUILDERS["alerting"]``.

Built from the public runtime modules only; ``runtime.factories`` imports this module lazily for
its ``BUILDERS`` table, so importing its private helpers here would be a cycle (CodeQL
``py/unsafe-cyclic-import``).

Wiring (all over the role's own Cosmos client, every read bounded and read-only):

* stores: ``alert_rules`` and ``incidents`` (declared by PRP-127);
* ``policy_violation``: the PRP-105 violation store (``policy_violations``);
* ``budget_threshold``: the stored budgets (``admin_config``) evaluated against the cost ledger
  with PRP-115's ``evaluate_budget``; only when the platform offers ``aggregate_stores``;
* ``recommendation``: a projected, partition-scoped query on ``recommendations``;
* ``control_failure``: NOT wired in the worker (the evidence bundle needs the API's evidence
  sources); such rules are skipped with ``signal_source_not_wired``.

Refusals are defined and logged: a platform with no ``documents`` backend ends the role as a
platform backend failure; a worker with no publisher stack ends it as
``RoleConfigError("alerting_publisher_unavailable")``; unknown or invalid ``NS_ALERTING_*``
settings end it as ``alerting_setting_unknown`` / ``alerting_setting_invalid``.

Settings: ``NS_ALERTING_INTERVAL_SECONDS`` (60, 30 to 3600).
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from neurosphere_core.clients import ClientLifetime
from neurosphere_core.platform.errors import PortUnavailableError
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_workers.alerting.worker import ROLE_NAME, AlertingWorker
from neurosphere_workers.notifications.wiring import build_publisher
from neurosphere_workers.runtime.adapters import PeriodicTick, TickWorker, WorkerRole
from neurosphere_workers.runtime.backends import WorkerPortName, select_worker_backends
from neurosphere_workers.runtime.roles import RoleConfigError

if TYPE_CHECKING:
    from neurosphere_core.finops.budget_eval import BudgetStatus

    from neurosphere_workers.runtime.factories import RuntimeConfig
    from neurosphere_workers.runtime.supervisor import RoleRunnable

__all__ = ["AlertingSettings", "build_alerting", "load_settings"]

ENV_PREFIX: Final = "NS_ALERTING_"
SETTING_INVALID: Final = "alerting_setting_invalid"
SETTING_UNKNOWN: Final = "alerting_setting_unknown"
PUBLISHER_UNAVAILABLE: Final = "alerting_publisher_unavailable"
_BUDGET_KIND: Final = "budget"
_MAX_BUDGETS: Final = 1000
_RECOMMENDATIONS: Final = "recommendations"


class AlertingSettings(BaseSettings):
    """``NS_ALERTING_INTERVAL_SECONDS`` (60): seconds between evaluation passes."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, frozen=True, extra="ignore")

    interval_seconds: float = Field(default=60.0, ge=30.0, le=3600.0)


def load_settings() -> AlertingSettings:
    known = {ENV_PREFIX + name.upper() for name in AlertingSettings.model_fields}
    if [k for k in os.environ if k.startswith(ENV_PREFIX) and k not in known]:
        raise RoleConfigError(SETTING_UNKNOWN)
    try:
        return AlertingSettings()
    except ValidationError:
        raise RoleConfigError(SETTING_INVALID) from None


async def build_alerting(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    from neurosphere_contracts.admin.v1.budget import SpendBudget
    from neurosphere_core.admin import CosmosAdminConfigRepository
    from neurosphere_core.finops.budget_eval import evaluate_budget
    from neurosphere_core.governance.policy.cosmos_store import CosmosViolationStore
    from neurosphere_core.incidents.cosmos_store import incident_stores_on_database
    from neurosphere_core.incidents.evaluator import AlertEvaluator
    from neurosphere_core.incidents.sources import (
        BudgetSource,
        CosmosRecommendationRows,
        RecommendationSource,
        SignalSource,
        ViolationSource,
    )
    from neurosphere_core.ledger.service import StoreLedgerReader

    backends = select_worker_backends(cfg.settings)
    for port in (WorkerPortName.documents, WorkerPortName.azure_workload_identity):
        if not backends.supports(port):
            raise PortUnavailableError(
                "platform_backend_missing",
                f"no backend for {port.value} on {cfg.settings.platform.value}",
            )
    settings = load_settings()
    customer = cfg.customer_id
    database = cfg.store.database
    cosmos = await backends.aport(
        WorkerPortName.documents,
        cfg.settings,
        lifetime=lifetime,
        database=database,
        cosmos_account=cfg.store.cosmos_account,
    )
    db = cosmos.get_database_client(database)
    publisher = build_publisher(cfg, cosmos)
    if publisher is None:
        raise RoleConfigError(PUBLISHER_UNAVAILABLE)
    sources: dict[str, SignalSource] = {
        "policy_violation": ViolationSource(
            CosmosViolationStore.from_client(cosmos, database=database)
        ),
        "recommendation": RecommendationSource(
            CosmosRecommendationRows(db.get_container_client(_RECOMMENDATIONS))
        ),
    }
    if backends.supports(WorkerPortName.aggregate_stores):
        _aggregates, ledger = backends.port(
            WorkerPortName.aggregate_stores,
            cfg.settings,
            documents=cosmos,
            database=database,
            db=db,
        )
        reader = StoreLedgerReader(ledger)
        repository = CosmosAdminConfigRepository.from_client(
            cosmos,
            database=database,
            cloud=cfg.cloud,  # type: ignore[arg-type]
        )

        async def statuses(
            customer_id: str, domain_id: str, now: datetime
        ) -> Sequence[BudgetStatus]:
            documents = await repository.list_by_kind(customer_id, _BUDGET_KIND, limit=_MAX_BUDGETS)
            found: list[BudgetStatus] = []
            for document in documents:
                budget: Any = document.body
                if not isinstance(budget, SpendBudget) or budget.domain_id.root != domain_id:
                    continue
                try:
                    found.append(await evaluate_budget(budget, reader, customer_id, now))
                except Exception:  # noqa: S112 - one bad budget never stops the others
                    continue
            return found

        sources["budget_threshold"] = BudgetSource(statuses)
    evaluator = AlertEvaluator(
        incident_stores_on_database(db),
        sources,
        publisher,
        customer_id=customer,
        cloud=cfg.cloud,
    )
    worker = AlertingWorker(evaluator)

    async def run() -> None:
        await worker.tick()

    tick = PeriodicTick(run, settings.interval_seconds)
    return WorkerRole(TickWorker(ROLE_NAME, tick), idle_seconds=cfg.worker.poll_seconds)
