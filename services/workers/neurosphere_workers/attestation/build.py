"""The ``attestation`` role builder (PRP-130 item 4): ``BUILDERS["attestation"]``.

Built from the public runtime modules only: ``runtime.factories`` imports this module lazily for
its ``BUILDERS`` table, so importing its private helpers here would be a cycle (CodeQL
``py/unsafe-cyclic-import``).

Wiring, over the role's own Cosmos client:

* stores: ``attestations`` and ``attestation_campaigns`` (declared by PRP-127);
* the catalog repository and the worker's OWN derived scope (``build_policy_stack`` +
  ``build_identity``): the role looks only at the domains that scope holds, never wider;
* the audit chain, a ``HitlService`` that can only OPEN and READ review items (its reviewer
  authorizer refuses every reviewer, so the role can never decide one) and, when the policy stack
  builds, the PRP-107 publisher. Without a publisher nothing is published and the pass says so;
  without HITL escalation and retire reviews are skipped with a reason code.

Settings: ``NS_ATTESTATION_INTERVAL_SECONDS`` (900), ``NS_ATTESTATION_SUBJECT_BUDGET`` (2000),
``NS_ATTESTATION_TIME_BUDGET_SECONDS`` (120); unknown or invalid values refuse the role.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from neurosphere_core.audit import AuditRepository
from neurosphere_core.auth.scope.permissions import Permission
from neurosphere_core.catalog.attestation.cosmos_store import attestation_stores_on_database
from neurosphere_core.catalog.attestation.directory import CatalogSubjectDirectory
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.hitl import HitlService
from neurosphere_core.hitl.decisions import DecisionLog
from neurosphere_core.platform.errors import PortUnavailableError

from neurosphere_workers.admin_platform import load_review_policies
from neurosphere_workers.attestation.engine import AttestationEngine
from neurosphere_workers.attestation.settings import load_attestation_settings
from neurosphere_workers.attestation.stamp import CatalogOwnerStamper
from neurosphere_workers.attestation.worker import ROLE_NAME, AttestationWorker
from neurosphere_workers.notifications.wiring import build_publisher
from neurosphere_workers.runtime.adapters import PeriodicTick, TickWorker, WorkerRole
from neurosphere_workers.runtime.backends import WorkerPortName, select_worker_backends
from neurosphere_workers.runtime.identity import build_identity, build_policy_stack

if TYPE_CHECKING:
    from neurosphere_workers.runtime.factories import RuntimeConfig
    from neurosphere_workers.runtime.supervisor import RoleRunnable

__all__ = ["build_attestation"]


class _NoReviewerAuthorizer:
    """The role opens and reads review items and never decides one."""

    async def can_review(
        self, principal_id: str, customer_id: str, domain_id: str, permission: Permission
    ) -> bool:
        return False


async def build_attestation(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    backends = select_worker_backends(cfg.settings)
    if not backends.supports(WorkerPortName.documents):
        raise PortUnavailableError(
            "platform_backend_missing",
            f"no backend for documents on {cfg.settings.platform.value}",
        )
    settings = load_attestation_settings()
    customer = cfg.customer_id
    database = cfg.store.database
    cosmos: Any = await backends.aport(
        WorkerPortName.documents,
        cfg.settings,
        lifetime=lifetime,
        database=database,
        cosmos_account=cfg.store.cosmos_account,
    )
    db = cosmos.get_database_client(database)
    catalog = backends.port(
        WorkerPortName.catalog_store, cfg.settings, documents=cosmos, database=database, db=db
    )
    audit = AuditRepository(
        backends.port(WorkerPortName.audit_chain, cfg.settings, documents=cosmos, database=database)
    )
    hitl_store, decision_store = backends.port(
        WorkerPortName.hitl_stores, cfg.settings, documents=cosmos, database=database
    )
    hitl = HitlService(
        hitl_store,
        DecisionLog(audit, decision_store),
        audit,
        await load_review_policies(cfg, cosmos),
        _NoReviewerAuthorizer(),
    )
    stack = build_policy_stack(
        cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
    )
    scopes = build_identity(
        cfg.settings, stack=stack, worker=cfg.worker, customer_id=customer
    ).scope_provider
    engine = AttestationEngine(
        attestation_stores_on_database(db),
        CatalogSubjectDirectory(catalog),
        scopes,
        audit,
        customer_id=customer,
        stamper=CatalogOwnerStamper(catalog),
        hitl=hitl,
        publisher=build_publisher(cfg, cosmos),
        subject_budget=settings.subject_budget,
        time_budget_seconds=settings.time_budget_seconds,
    )
    worker = AttestationWorker(engine)

    async def run() -> None:
        await worker.tick()

    tick = PeriodicTick(run, settings.interval_seconds)
    return WorkerRole(TickWorker(ROLE_NAME, tick), idle_seconds=cfg.worker.poll_seconds)
