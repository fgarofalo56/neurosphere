"""PRP-117 item 4: the ``estate_stores`` worker port (Azure registration, options, binding)."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.admin.estate import (
    ConnectorLeaseStore,
    ConnectorStatusRepository,
    UsageReportRepository,
)
from neurosphere_core.admin.estate.cosmos import (
    CosmosConnectorLeaseStore,
    CosmosConnectorStatusRepository,
    CosmosUsageReportRepository,
)
from neurosphere_core.cloud import Settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_workers.runtime.backends import WorkerPortName, select_worker_backends


class _Db:
    """Records which containers the port asked for."""

    def __init__(self) -> None:
        self.names: list[str] = []

    def get_container_client(self, name: str) -> Any:
        self.names.append(name)
        return object()


def test_the_azure_target_builds_the_three_stores_over_their_containers() -> None:
    settings = Settings(env="local")
    db = _Db()
    stores = select_worker_backends(settings).port(WorkerPortName.estate_stores, settings, db=db)
    leases, statuses, usage = stores
    assert isinstance(leases, ConnectorLeaseStore) and isinstance(leases, CosmosConnectorLeaseStore)
    assert isinstance(statuses, ConnectorStatusRepository)
    assert isinstance(statuses, CosmosConnectorStatusRepository)
    assert isinstance(usage, UsageReportRepository)
    assert isinstance(usage, CosmosUsageReportRepository)
    assert sorted(db.names) == ["connector_status", "estate_usage"]
    # the runner's lease store is the one the status repository fences against
    assert leases is statuses.leases


def test_options_are_strict() -> None:
    settings = Settings(env="local")
    backends = select_worker_backends(settings)
    with pytest.raises(TypeError, match="bogus"):
        backends.port(WorkerPortName.estate_stores, settings, db=_Db(), bogus=1)
    with pytest.raises(KeyError):
        backends.port(WorkerPortName.estate_stores, settings)  # ``db`` is required


def test_a_target_without_a_backend_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurosphere_core.platform import registry
    from neurosphere_core.platform.errors import PortUnavailableError

    monkeypatch.setattr(registry, "entry_points", lambda *, group: [])  # no adapter installed
    settings = Settings(env="local", platform=DeploymentTarget.AWS)
    with pytest.raises(PortUnavailableError):
        select_worker_backends(settings).port(WorkerPortName.estate_stores, settings, db=_Db())
