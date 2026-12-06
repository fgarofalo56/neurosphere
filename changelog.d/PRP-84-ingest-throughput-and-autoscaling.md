### Added
- Ingest backpressure: `NS_INGEST_MAX_IN_FLIGHT` caps concurrent ingest requests per API process, and an over-limit request gets HTTP 429 with the new reason `ingest_overloaded` (PRP-84).
- `NS_INGEST_PUBLISH_CONCURRENCY` bounds concurrent Event Hubs publishes per process (PRP-84).
- A `WEB_CONCURRENCY` override sets the API worker process count, and a multi-instance test checks that the limits hold per process (PRP-84).
- Helm `autoscaling.*` values add an HPA or a KEDA ScaledObject, a PodDisruptionBudget, and `workers.pools`. Only ingestion scales (#494); the other worker roles stay pinned (PRP-84).
- App Service autoscale for the API, off by default, with workers pinned (PRP-84).
- Ingest end-to-end probe and runner under `tests/load/ingest_e2e`, which write dated evidence (PRP-84).
- Runbook `docs/runbooks/ingest-scaling.md` covers limits, scaling signals and tuning (PRP-84).

### Changed
- Real-Azure throughput and autoscale profiles remain OPEN (PRP-66); this change was verified against the local emulator stack only (PRP-84).
