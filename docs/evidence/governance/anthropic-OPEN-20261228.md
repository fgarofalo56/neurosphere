# Anthropic organisation usage: OPEN (not run), PRP-136 item 13

No vendor call was made and the checklist script was not run. This note is the OPEN record, not a run.

- Cap: USD 5 set by the owner, USD 0 spent.

Why it did not run (2026-12-28 UTC): the owner approved the item on 2026-12-27 and withdrew it at close-out. No organisation was named and no admin key or salt secret was installed.

What closes it: an owner-named organisation, a Console Admin key and a salt of at least 16 bytes as vault secrets, and the `connector_runner` worker role on the deployment (the hosted profile does not set it). Still unverified: the beta header, `data_refreshed_at`, rate limits, and Claude Code for Enterprise (issue 616).
