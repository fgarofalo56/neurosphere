"""Document-store ports: designated in place (re-exported, never moved or edited).

Names in ``LAZY`` live in modules that import an Azure SDK at import time, so they resolve lazily
(see ``_lazy``); the ``TYPE_CHECKING`` block keeps them visible to type checkers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from neurosphere_core.actions.control import ExecutionControl
from neurosphere_core.actions.store import IntentStore
from neurosphere_core.aggregates.store import AggregateStore
from neurosphere_core.audit.store import AuditStore
from neurosphere_core.catalog.protocol import CatalogRepository, GraphQuery
from neurosphere_core.catalog.repo.backend import DocBackend
from neurosphere_core.catalog.review_queue import ReviewQueue
from neurosphere_core.deploy.register.store import RegisterStore
from neurosphere_core.evaluation.store import EvaluationStore
from neurosphere_core.ledger.store import LedgerStore
from neurosphere_core.ledger.totals import LedgerReader
from neurosphere_core.platform.ports._lazy import lazy_getattr
from neurosphere_core.pricing.store import PriceSnapshotStore
from neurosphere_core.recommendations.store import RecommendationStore

if TYPE_CHECKING:
    from neurosphere_core.admin.store import AdminConfigRepository
    from neurosphere_core.auth.revocation.store import RevocationReader, RevocationStore
    from neurosphere_core.auth.scope.policy import PolicyRepository
    from neurosphere_core.auth.scope.policy_admin import PolicyAdminRepository
    from neurosphere_core.gateway.store import GatewayStore
    from neurosphere_core.hitl.decisions import DecisionStore
    from neurosphere_core.hitl.store import HitlStore
    from neurosphere_core.mcp.store import McpServerStore

LAZY: dict[str, str] = {
    "AdminConfigRepository": "neurosphere_core.admin.store",
    "DecisionStore": "neurosphere_core.hitl.decisions",
    "GatewayStore": "neurosphere_core.gateway.store",
    "HitlStore": "neurosphere_core.hitl.store",
    "McpServerStore": "neurosphere_core.mcp.store",
    "PolicyAdminRepository": "neurosphere_core.auth.scope.policy_admin",
    "PolicyRepository": "neurosphere_core.auth.scope.policy",
    "RevocationReader": "neurosphere_core.auth.revocation.store",
    "RevocationStore": "neurosphere_core.auth.revocation.store",
}

__getattr__ = lazy_getattr(__name__, LAZY)

__all__ = [
    "AdminConfigRepository",
    "AggregateStore",
    "AuditStore",
    "CatalogRepository",
    "DecisionStore",
    "DocBackend",
    "EvaluationStore",
    "ExecutionControl",
    "GatewayStore",
    "GraphQuery",
    "HitlStore",
    "IntentStore",
    "LedgerReader",
    "LedgerStore",
    "McpServerStore",
    "PolicyAdminRepository",
    "PolicyRepository",
    "PriceSnapshotStore",
    "RecommendationStore",
    "RegisterStore",
    "ReviewQueue",
    "RevocationReader",
    "RevocationStore",
]
