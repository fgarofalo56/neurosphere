# Purview read: OPEN (not run), PRP-136 item 8

No Purview account was contacted. This note is the OPEN record, not a run.

- Cap: USD 0, USD 0 spent.

Why it did not run (2026-12-28 UTC): the owner approved the item on 2026-12-27 (an existing account is held) and withdrew it at close-out. No account was named and no role was granted. PRP-120 ships no live script, so the read is a manual procedure through the connector runner.

Two findings from the other connector runs apply here and would have stopped this one as well on the hosted deployment (see `m365-copilot-20261228T033122Z.md` and `entra-identity-20261228T033122Z.md`): a managed-identity connector cannot get a token with the workers' system-assigned identity, and a first run that fails at worker start is not retried for the full interval.

What closes it: those two defects fixed, an owner-named account, the Data Reader role granted by the owner to the identity the connector uses, then one read with no scan and no edit.

Government: OPEN; the connector refuses it.
