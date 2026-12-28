# GitHub Copilot and Cursor: OPEN, PRP-136 item 11

No vendor call was made and the checklist script was not run. This note is the OPEN record, not a run.

- Cap: USD 1 set by the owner (the checklist script refuses 0), USD 0 spent.

| Vendor | Outcome | Reason |
|---|---|---|
| GitHub Copilot (seats, usage metrics) | OPEN (not run) | approved on 2026-12-27, withdrawn at close-out on 2026-12-28; no organisation was named and no token or salt secret was installed |
| GitHub Copilot audit events | OPEN (not built) | issue 603 |
| Cursor | OPEN (not built) | no verifiable official documentation; listed `not_built` in `docs/connectors/estate-coverage.md` |

What closes the GitHub Copilot read: an owner-named organisation with Copilot Business or Enterprise, an organisation owner's read-only token and a salt of at least 16 bytes as vault secrets, the usage metrics policy enabled, and the `connector_runner` worker role on the deployment (the hosted profile does not set it).
