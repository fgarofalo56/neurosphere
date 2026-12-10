"""Neutral port Protocols. Import-light: importing this package loads no vendor SDK.

Designated Protocols whose home module imports an Azure SDK resolve lazily on first access
(``LAZY`` in each family module); every name in ``__all__`` stays importable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from neurosphere_core.platform.ports import documents as _documents
from neurosphere_core.platform.ports import models as _models
from neurosphere_core.platform.ports import search as _search
from neurosphere_core.platform.ports._lazy import lazy_getattr
from neurosphere_core.platform.ports.analytics import AnalyticsAdapter
from neurosphere_core.platform.ports.documents import (
    AggregateStore,
    AuditStore,
    CatalogRepository,
    DocBackend,
    EvaluationStore,
    ExecutionControl,
    GraphQuery,
    IntentStore,
    LedgerReader,
    LedgerStore,
    PriceSnapshotStore,
    RecommendationStore,
    RegisterStore,
    ReviewQueue,
)
from neurosphere_core.platform.ports.events import EventPublisher
from neurosphere_core.platform.ports.models import Judge
from neurosphere_core.platform.ports.search import AuthorizedSearch
from neurosphere_core.platform.ports.secrets import SecretReader
from neurosphere_core.platform.ports.siem import SiemSink
from neurosphere_core.platform.ports.telemetry import (
    TelemetryExporterFactory,
    TelemetryExporters,
)
from neurosphere_core.platform.ports.tokens import AccessToken, TokenProvider

if TYPE_CHECKING:
    from neurosphere_core.admin.store import AdminConfigRepository
    from neurosphere_core.auth.revocation.store import RevocationReader, RevocationStore
    from neurosphere_core.auth.scope.policy import PolicyRepository
    from neurosphere_core.auth.scope.policy_admin import PolicyAdminRepository
    from neurosphere_core.copilot.models.protocol import ModelAdapter
    from neurosphere_core.gateway.store import GatewayStore
    from neurosphere_core.hitl.decisions import DecisionStore
    from neurosphere_core.hitl.store import HitlStore
    from neurosphere_core.mcp.store import McpServerStore
    from neurosphere_core.search.indexer import IndexSink

LAZY: dict[str, str] = {**_documents.LAZY, **_models.LAZY, **_search.LAZY}

__getattr__ = lazy_getattr(__name__, LAZY)

__all__ = [
    "AccessToken",
    "AdminConfigRepository",
    "AggregateStore",
    "AnalyticsAdapter",
    "AuditStore",
    "AuthorizedSearch",
    "CatalogRepository",
    "DecisionStore",
    "DocBackend",
    "EvaluationStore",
    "EventPublisher",
    "ExecutionControl",
    "GatewayStore",
    "GraphQuery",
    "HitlStore",
    "IndexSink",
    "IntentStore",
    "Judge",
    "LedgerReader",
    "LedgerStore",
    "McpServerStore",
    "ModelAdapter",
    "PolicyAdminRepository",
    "PolicyRepository",
    "PriceSnapshotStore",
    "RecommendationStore",
    "RegisterStore",
    "ReviewQueue",
    "RevocationReader",
    "RevocationStore",
    "SecretReader",
    "SiemSink",
    "TelemetryExporterFactory",
    "TelemetryExporters",
    "TokenProvider",
]
