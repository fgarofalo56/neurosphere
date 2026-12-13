"""Data-plane ports on PostgreSQL (ledger, aggregates, outbox...). Empty stub: PRP-90 owns it.

**PRP-90 registers ``worker_documents`` here, once the worker roles can run.** The workers read
"``worker_documents`` is registered" as "this platform can run the role"
(``neurosphere_workers.runtime.factories``). Registered too early it lets ``detections`` build
without its stores, and ``policy_eval``, ``notifications``, ``gateway_poll`` and
``foundry_discovery`` construct a Cosmos client of their own (the last two in
``connector_config.loader``) on a platform without Cosmos DB. Those must use the worker backends
first.

What the role builders expect of the port:

* the factory is async and gets a context with a ``lifetime``, plus the options ``cosmos_account``
  and ``client_factory`` (neither means anything here, so it accepts and ignores them);
* it returns ``PgDocuments(shared_database(ctx, backends))`` (``registry.composition``), the only
  handle the registered worker ports accept. Builders pass it on as ``documents``, without a
  lifetime, and pass the result of its ``get_database_client(name)`` as the ``db`` option;
* it creates nothing: the operator applies the schema.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from neurosphere_core.platform.registry import BackendRegistry

__all__ = ["register"]


def register(registry: BackendRegistry) -> None:
    """Registers nothing until PRP-90 fills it: those ports stay ``platform_backend_missing``."""
