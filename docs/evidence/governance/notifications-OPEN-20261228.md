# Notification delivery per channel: OPEN (not run), PRP-136 item 4

No channel was created and no message was sent. This note is the OPEN record, not a run.

- Cap: USD 0, USD 0 spent.

| Channel | Outcome | Reason |
|---|---|---|
| Webhook with HMAC | OPEN (not run) | the owner approved the item on 2026-12-27 and withdrew it at close-out on 2026-12-28; no receiver or signing key was supplied |
| Teams (Workflows webhook) | OPEN (not run) | not approved |
| Email | OPEN (not built) | PRP-107 did not build an email transport |

Read from the hosted deployment (image 0.1.0-rc.16) on 2026-12-28: component `notifications` `ok`, zero channels.

Found while preparing, from the source: the channel test route sends directly and writes no delivery row, so the deliveries read in this item's procedure needs a real event (a policy violation), not the test call. The item's procedure should say so.

What closes it: an owner-run receiver that checks the signature, its address and signing key as two vault secrets the API and worker identities can read, then one test call and one real event.
