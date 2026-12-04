### Added
- North-star governance acceptance test `tests/integration/real_stack/test_north_star.py`: register and approve an agent version, capture and classify its interactions, open a policy violation, notify the steward, suspend the version through maker-checker, and verify the governance trail, the audited content read and a secrecy sweep against the local emulators (PRP-109, PR #467).
- `GET /api/v1/governance/trail` and the governance trail page (`/governance/trail?violation_id=`), linked from the violation page; ten steps with audit ids, `complete` and `chain_verified` (PRP-109, PR #467).
- Governance demo world, local notification sink (compose profile `governance`) and `make north-star-up`, `north-star-check`, `north-star-down` (PRP-109, PR #467).
- Hosted `governanceProfile` (`off` or `north-star`) for the demo and App Service templates, the `deploy-hosted.yml` `governance_profile` input and `north-star-readiness` job, `scripts/gates/north_star_seed.py`, `north_star_teardown.py`, the hosted spec `frontend/tests/hosted/north-star.spec.ts` and the offline evidence validator `scripts/gates/north_star_evidence.py`. The hosted run stays OPEN until an operator runs it (PRP-109, PR #467).
- North-star demo walkthrough `docs/walkthroughs/north-star.md` (PRP-109, PR #467).

### Fixed
- The system-settings route now stores the `interaction_capture` and `notifications` settings, so capture and notification channels can be turned on without writing the store directly (PRP-109, #466).
- Cosmos admin config rows keep explicit nulls, so a stored `interaction_capture` setting (and `mcp_server` with a null credential) reads back (PRP-109, #468).
- Captured interactions carry the event's agent id, so content policies can open violations on real captures (PRP-109, #468).
- A verified `agent_version_suspend` resolves the violations named in its evidence with the intent id and an audited `govpolicy.violation_resolve`; a later evaluator run does not reopen them from the same evidence (PRP-109, #468).
- Concurrent audit appends to one chain no longer drop captures: appends are serialized per chain within a process and back off on cross-process collisions (PRP-109, #468).
