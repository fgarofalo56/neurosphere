### Added
- Worker composition seam (PRP-88, PR #520). All 15 worker roles get their stores, event consumer and object stores from `neurosphere_workers.runtime.backends.select_worker_backends`, which picks the provider for the active `NS_PLATFORM`. On Azure, `runtime/backends_azure.py` builds the same objects as before and never loads the `neurosphere.backends` entry points. Azure is the only platform with registered backends so far.
- `neurosphere_core.eventstream`: the `EventConsumer` port, an in-memory implementation and an Event Hubs adapter. The position is committed only after the handler returns, and the optional `on_committed` callback runs after the commit.
- `neurosphere_core.objectstore`: the `ObjectStore` port, an in-memory implementation and an Azure Blob adapter. `put_if_absent` returns whether the object was created.
- Shared conformance checks for both ports in `tests/conformance/eventstream` and `tests/conformance/objectstore`, for later Kafka, S3 and Google Cloud Storage adapters to run against.
- Composition and container-binding goldens for the worker roles (`services/workers/tests/worker_backends`), and an AST test that fails when a neutral worker module imports Azure.

### Changed
- On a platform with no registered backend, the worker process logs `capability_unavailable` with reason `platform_backend_missing` and exits with code 3. It never falls back to Azure.
- The archive and quarantine sinks, the archive reader, the lifecycle archive backend and the API replay reader take an `ObjectStore`. They still accept an Azure container client.
- The archive and quarantine sinks now report timeouts, connection errors and every 5xx response as transient dependency errors. Some of these used to surface as raw SDK errors.
- The Cosmos outbox, checkpoint and apply-record stores moved to their own modules. The old import paths keep working.
- The architecture ratchet `KNOWN_LEAKS` drops from 31 to 18 entries.
