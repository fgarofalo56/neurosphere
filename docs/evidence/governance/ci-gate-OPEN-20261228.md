# CI registration gate with workload identity federation: OPEN (not run), PRP-136 item 15

No workflow ran and no application or federated credential was created. This note is the OPEN record, not a run.

- Cap: USD 2 set by the owner, USD 0 spent.

Why it did not run (2026-12-28 UTC): the owner approved the item on 2026-12-27 and withdrew it at close-out. No test repository or application was supplied.

Found while preparing, from the source and the hosted settings, and not yet in `docs/integrations/cicd.md`:

- The hosted API accepts only the bare client id as the token audience; a token whose audience has the `api://` form is refused.
- An app-only token never matches the Entra role mapping. The workflow's identity needs a `viewer` row in the policy store, and its principal id there is a pseudonym that an operator can only learn from the audit record of a first, refused call.
- An exit 0 needs the policy plane on, otherwise `policy_clean` is unknown and the check exits 2.
- The API site is private, so the workflow must call the frontend origin.

What closes it: an owner-created application with a federated credential for a private test repository, the policy-store row above, then the three runs (registered and approved, unregistered, credential removed).

Government: OPEN, no run.
