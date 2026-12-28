"""Action executor worker (PRP-17 item 2): the single durable path that changes real systems.

Composition (the API's validate step only ever calls ``dry_run``; apply/rollback live here)::

    rechecker = PolicyPermissionRechecker(cloud=..., policy_repository=..., revocation_checker=...)
    service = ActionService(store, auditor=..., rechecker=rechecker, execution_control=control)
    registry = WriteTargetRegistry(); registry.register(foundry_swap_connector)
    executor = ActionExecutor(service, registry, execution_control=control, worker_id="exec-1")
    worker = ActionExecutorWorker(executor, store)
    await WorkerRunner(worker, checkpoint_store).run()
    # Review-reconcile sweep (closes review items the executor hook could not):
    sweep = ReviewReconcileWorker(hitl_service, service, auditor=action_auditor)
    await WorkerRunner(sweep, checkpoint_store).run()
"""

from neurosphere_workers.actions.canary import CANARY_OUTCOMES, CanaryProbe, VerifyOnlyCanary
from neurosphere_workers.actions.completion import (
    FinishedHook,
    ReviewItemCompletion,
    ReviewItemOutcomes,
)
from neurosphere_workers.actions.deploy import DEPLOY_ACTION_CONNECTORS, DeployConnector
from neurosphere_workers.actions.executor import (
    APPLY_FAILED_RESTORE_FAILED,
    APPLY_FAILED_RESTORED,
    APPLY_NOT_OBSERVED,
    APPLY_WINDOW_OPEN,
    DEFAULT_LEASE,
    DEFAULT_LEASE_RENEWAL,
    DEFAULT_MAX_CONNECTOR_CALL,
    DEFAULT_RETRY_POLICY,
    EXECUTOR_ERROR,
    LEASE_LOST,
    RETRY_BUDGET_EXHAUSTED,
    ROLLBACK_FAILED,
    ActionExecutor,
    ExecutionReport,
    ReportOutcome,
)
from neurosphere_workers.actions.reconcile import (
    DEFAULT_ORPHAN_GRACE,
    DEFAULT_PASS_INTERVAL,
    DEFAULT_RECONCILE_BATCH_LIMIT,
    RECONCILE_OPERATION,
    ReconcileOutcome,
    ReconcileReport,
    ReviewReconcileWorker,
)
from neurosphere_workers.actions.targets import DEFAULT_ACTION_CONNECTORS, resolve_connector
from neurosphere_workers.actions.worker import (
    DEFAULT_BATCH_LIMIT,
    MAX_LOCAL_PAUSE,
    ActionExecutorWorker,
)

__all__ = [
    "APPLY_FAILED_RESTORED",
    "APPLY_FAILED_RESTORE_FAILED",
    "APPLY_NOT_OBSERVED",
    "APPLY_WINDOW_OPEN",
    "CANARY_OUTCOMES",
    "DEFAULT_ACTION_CONNECTORS",
    "DEFAULT_BATCH_LIMIT",
    "DEFAULT_LEASE",
    "DEFAULT_LEASE_RENEWAL",
    "DEFAULT_MAX_CONNECTOR_CALL",
    "DEFAULT_ORPHAN_GRACE",
    "DEFAULT_PASS_INTERVAL",
    "DEFAULT_RECONCILE_BATCH_LIMIT",
    "DEFAULT_RETRY_POLICY",
    "DEPLOY_ACTION_CONNECTORS",
    "EXECUTOR_ERROR",
    "LEASE_LOST",
    "MAX_LOCAL_PAUSE",
    "RECONCILE_OPERATION",
    "RETRY_BUDGET_EXHAUSTED",
    "ROLLBACK_FAILED",
    "ActionExecutor",
    "ActionExecutorWorker",
    "CanaryProbe",
    "DeployConnector",
    "ExecutionReport",
    "FinishedHook",
    "ReconcileOutcome",
    "ReconcileReport",
    "ReportOutcome",
    "ReviewItemCompletion",
    "ReviewItemOutcomes",
    "ReviewReconcileWorker",
    "VerifyOnlyCanary",
    "resolve_connector",
]
