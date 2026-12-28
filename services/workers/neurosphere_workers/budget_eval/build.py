"""The ``budget_eval`` role builder (PRP-115 item 2): ``BUILDERS["budget_eval"]``.

Built from the public runtime modules only; ``runtime.factories`` imports this module lazily for
its ``BUILDERS`` table, so importing its private helpers here would be a cycle (CodeQL
``py/unsafe-cyclic-import``).

Refusals are defined and logged: a platform with no ``documents`` or ``aggregate_stores`` backend
ends the role as a platform backend failure; a worker with no publisher stack (no tenant or key)
ends it as ``RoleConfigError("budget_eval_publisher_unavailable")``. Nothing starts half built.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

from neurosphere_core.admin import CosmosAdminConfigRepository
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.ledger.service import StoreLedgerReader
from neurosphere_core.platform.errors import PortUnavailableError
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_workers.budget_eval.worker import MAX_BUDGETS, ROLE_NAME, BudgetEvalWorker
from neurosphere_workers.notifications.wiring import build_publisher
from neurosphere_workers.runtime.adapters import PeriodicTick, TickWorker, WorkerRole
from neurosphere_workers.runtime.backends import WorkerPortName, select_worker_backends
from neurosphere_workers.runtime.roles import RoleConfigError

if TYPE_CHECKING:
    from neurosphere_workers.runtime.factories import RuntimeConfig
    from neurosphere_workers.runtime.supervisor import RoleRunnable

__all__ = ["BudgetEvalSettings", "build_budget_eval", "load_settings"]

ENV_PREFIX: Final = "NS_BUDGET_EVAL_"
SETTING_INVALID: Final = "budget_eval_setting_invalid"
SETTING_UNKNOWN: Final = "budget_eval_setting_unknown"
PUBLISHER_UNAVAILABLE: Final = "budget_eval_publisher_unavailable"
_BUDGET_KIND: Final = "budget"


class BudgetEvalSettings(BaseSettings):
    """``NS_BUDGET_EVAL_INTERVAL_SECONDS`` (900): seconds between evaluation passes."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, frozen=True, extra="ignore")

    interval_seconds: float = Field(default=900.0, ge=60.0, le=86400.0)


def load_settings() -> BudgetEvalSettings:
    known = {ENV_PREFIX + name.upper() for name in BudgetEvalSettings.model_fields}
    if [k for k in os.environ if k.startswith(ENV_PREFIX) and k not in known]:
        raise RoleConfigError(SETTING_UNKNOWN)
    try:
        return BudgetEvalSettings()
    except ValidationError:
        raise RoleConfigError(SETTING_INVALID) from None


async def build_budget_eval(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    backends = select_worker_backends(cfg.settings)
    # Its only output is notifications, which only a platform with the Azure identity delivers.
    for port in (
        WorkerPortName.documents,
        WorkerPortName.aggregate_stores,
        WorkerPortName.azure_workload_identity,
    ):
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
    _aggregates, ledger = backends.port(
        WorkerPortName.aggregate_stores, cfg.settings, documents=cosmos, database=database, db=db
    )
    repository = CosmosAdminConfigRepository.from_client(
        cosmos,
        database=database,
        cloud=cfg.cloud,  # type: ignore[arg-type]
    )

    async def budgets() -> Sequence[Any]:
        documents = await repository.list_by_kind(customer, _BUDGET_KIND, limit=MAX_BUDGETS)
        return [d.body for d in documents]

    worker = BudgetEvalWorker(
        budgets, StoreLedgerReader(ledger), publisher, customer_id=customer, cloud=cfg.cloud
    )

    async def run() -> None:
        await worker.tick()

    tick = PeriodicTick(run, settings.interval_seconds)
    return WorkerRole(TickWorker(ROLE_NAME, tick), idle_seconds=cfg.worker.poll_seconds)
