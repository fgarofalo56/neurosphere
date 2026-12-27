### Added
- Kafka event publisher, event consumer and SIEM sink for `NS_PLATFORM` `aws`, `gcp` and `kubernetes`, configured by `NS_KAFKA_*`; `NS_AUDIT_SIEM_SINK` accepts `kafka` (PRP-92).
- Object stores for Amazon S3 and compatible stores (`aws`, `kubernetes`) and Google Cloud Storage (`gcp`), with atomic create-if-absent and a startup probe (PRP-92).
- Compose fragments and conformance suites for Kafka, S3 and GCS, run by `scripts/portable/run_conformance.py`. No real cloud service was run, and outside `NS_ENV=local` these backends do not start until PRP-94 supplies credentials (PRP-92).

### Changed
- The ingest edge picks its publisher from `NS_PLATFORM`; Azure still uses Event Hubs (PRP-92).
