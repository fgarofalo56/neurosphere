### Added
- PostgreSQL stores for the cost ledger, aggregates, outbox, checkpoints, ingestion state, price snapshots, interaction index, capture policies, notification outbox, connector status and usage, and ledger and catalog deletion on `aws`, `gcp` and `kubernetes` (PRP-90).
- The `ingestion`, `projections` and `aggregates` worker roles run on those platforms. Other roles still refuse to start there, and outside `NS_ENV=local` PostgreSQL cannot be reached until PRP-94 supplies credentials (PRP-90).

### Changed
- Off Azure the API reads the replay archive from the platform object store (PRP-90).
- Events containing U+0000 are now rejected on every platform, Azure included: ingest returns `invalid_event` for that event and accepts the rest of the request, and the normalizer quarantines one that reaches it as `invalid_schema` (PRP-90).
- On every platform, an event that a store refuses as invalid is quarantined as `invalid_schema` instead of being redelivered without limit (PRP-90).
