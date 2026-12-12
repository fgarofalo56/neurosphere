# Playwright note, 2026-12-08, image 0.1.0-rc.7

**Not run.** `frontend/tests/hosted/north-star.spec.ts` needs three signed-in identities: steward A
(maker), steward B (checker) and an auditor. Only one human identity exists in the tenant for this
campaign (the operator), so steward B, the checker for maker-checker, cannot be supplied. The spec
refuses to start without all three storage states, and running it with one identity in two roles
would defeat the maker-checker control it tests. No result line exists, and no step is claimed.
