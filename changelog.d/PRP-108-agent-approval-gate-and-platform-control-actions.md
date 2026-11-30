### Added
- Five approved platform-control action kinds for NeuroSphere state, with audited apply/read-back verification and bounded rollback snapshots; AgentVersion submit/status/suspend routes and approval panel (PRP-108, PR #433).
- Platform-control operator runbook covering canonical targets, second-steward approval, REST-only capture/binding drafting, process disable and hosted container prerequisites; refreshed API reference.

### Security
- Pin self-approval prohibition for all five governance kinds regardless of stored review-policy overrides.
- Clear forged AgentVersion approval on ordinary create/import and preserve stored approval on PUT. Registration enforcement on ordinary lifecycle activation remains deferred to PRP-76; no universal activation enforcement or external-system effect is claimed.
