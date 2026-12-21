### Added
- Admin page `/admin/lifecycle` (area "Holds and requests"): the worker mode in a persistent banner, legal holds placed and released through a confirm dialog, erasure, pseudonymization and deletion requests with dry run on by default and a typed confirmation for a real request, outcomes in plain words, and a read-only residency card (PRP-83).
- `NS_RESIDENCY_APPROVED_REGIONS`: domain creation is refused with `residency_region_not_approved` or `residency_region_wrong_cloud` outside the approved set; `GET /api/v1/admin/platform/residency` reports each domain as inside, outside or unknown, plus the interaction content store (PRP-83).
- Allowed-read audit on catalog entity get and list, lineage, catalog export and recertifications, map viewport, search, neighbourhood and impact, replay trace list and detail, and saved-report list and read, with a test that enumerates every route and fails on a read route that neither audits nor carries a reasoned exemption (PRP-83).
- Optional customer-managed-key parameters on the Cosmos DB, storage and Event Hubs Bicep modules, and an enforcement parameter on the Search module; defaults keep platform-managed keys. Event Hubs needs Premium, and storage, Event Hubs and Search keys are refused in Azure Government (PRP-83).
- Runbook `docs/runbooks/data-protection.md`; GDPR library rows for articles 5, 17 and 44 moved from planned to designed with repository paths (PRP-83).

### Changed
- The lifecycle job key now includes the run kind: a real request and a dry run of the same target are separate jobs. Jobs queued before this change keep their old key and do not match new ones (PRP-83).
- Lifecycle request and hold views return `subject_ref` (the first 12 hex characters of the SHA-256 of the subject id) and `target_summary`; the hold view no longer returns `subject_id` (PRP-83).
