### Added
- Route `POST /api/v1/catalog/access/could` (alias `/catalog/access/could`, `data.read`) and a "Who could use this data" panel on the data access page: collected entitlements of run-as identities beside observed use, with coverage that is never complete (PRP-119).
- Advisory recommendation kinds `unused_entitlement` and `excess_write_entitlement`, off by default (`NS_WORKER_DETECT_OVER_PRIVILEGE`, `NS_WORKER_DETECT_UNUSED_ENTITLEMENT_DAYS`) (PRP-119).
- Governance policy rule `identity_entitlement` is now available to build and publish (PRP-119).
