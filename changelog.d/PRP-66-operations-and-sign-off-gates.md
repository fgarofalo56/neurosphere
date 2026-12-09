### Added
- Operations and sign-off gate evidence from operator-attended runs (PRP-66): live deploy apply and live uninstall PASS in a throwaway resource group; hosted operator checks PARTIAL; the hosted 0.1.0-rc.7 everything-on deploy and signed-in walk PARTIAL (55 of 70 routes); the hosted north-star profile PARTIAL (readiness and seed pass, the governance chain needs a second steward); the map frame rate re-measure recorded as capped by Remote Desktop, not as a hardware result. Sized load, failover, restore, real-Azure ingest, the manual accessibility sign-off and every Government item carry OPEN notes with what closes each.

### Changed
- Gate register rows G01, G02, G07, G09, G12 and G17 cite the new evidence and add no production, SLA, Government or authorization claim.

### Fixed
- `scripts/gates/deploy_apply_live.py` writes a scope timestamp the register accepts (`Z`, not `+00:00`).
- The hosted navigation walk keeps every route result when a route fails (Playwright restarts the worker after a failure), so `nav-walk.json` no longer lists every route as unfinished.
- The hosted north-star seed creates catalog entities after a 403 lookup (the catalog answers 403, never 404, for a missing id), and teardown records such a lookup as absent.
