# Key Vault key wrap and interaction store: OPEN (not run), PRP-136 item 2

No interaction was stored or read, and no wrap or unwrap call was made by this run. This note is the OPEN record, not a run.

- Cap: USD 5 set by the owner, USD 0 spent. No vault was created.
- Plan agreed with the owner on 2026-12-27: store and read back one synthetic interaction through the hosted deployment's existing key, without disabling the key version (a PARTIAL at best).

Why it did not run (2026-12-28 UTC): the store path only accepts content for a domain with an active capture policy, and capture could not be turned on. The capture proposal on the hosted deployment (image 0.1.0-rc.16) was approved but its apply failed, and the intent then stuck (see `north-star-rerun-20261228T041700Z.md`, defects 3 to 5).

Read from the deployment, for the record: capture status `off`, reason `no_policy`, `configured: true`, zero capture policies; component `interaction_capture` `disabled`, `interaction_explorer` `ok`. That shows the key setting is stored. It does not show that a wrap or an unwrap works.

What closes it: the capture defects fixed and deployed, an active capture policy on a synthetic domain, an investigator grant for the reader, then one store and one read. The fail-closed step needs a throwaway vault and key and a repointed setting, which the owner declined on the shared hosted deployment.

Government: OPEN, no run. No claim about key wrap follows from this note.
