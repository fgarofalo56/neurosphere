### Added
- PostgreSQL stores for the cost ledger, aggregates, outbox, checkpoints, ingestion state, price snapshots, interaction index, capture policies, notification outbox, connector status and usage, and ledger and catalog deletion on `aws`, `gcp` and `kubernetes` (PRP-90).
- The `ingestion`, `projections` and `aggregates` worker roles run on those platforms. Other roles still refuse to start there, and outside `NS_ENV=local` PostgreSQL cannot be reached until PRP-94 supplies credentials (PRP-90).

### Changed
- Off Azure the API reads the replay archive from the platform object store (PRP-90).
