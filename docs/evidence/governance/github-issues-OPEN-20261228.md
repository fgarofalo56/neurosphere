# GitHub Issues ticket creation: OPEN (not run), PRP-136 item 16

No issue was drafted or created and the checklist script was not run. This note is the OPEN record, not a run.

- Cap: USD 0, USD 0 spent.

Why it did not run (2026-12-28 UTC): three things were missing on the hosted deployment (image 0.1.0-rc.16), and the owner withdrew the item at close-out.

- A ticket is drafted from an incident, and there is no route to create one by hand. Incidents come from the `alerting` worker role, which the hosted profile does not run, fed by a real signal such as the north-star violation, which was not reached (see `north-star-rerun-20261228T041700Z.md`).
- The ticket action runs through the action executor. The `actions` worker role is off on the hosted deployment since 2026-12-28, because one refused apply left an intent retrying without end.
- The `NS_TICKETS_GITHUB_*` settings are not in the hosted profile, and no repository or token was supplied.

Found while preparing, from the source: no API route closes a created issue on request; the executor only rolls back on a failed canary or verify. The item's "closed" step would be done by the operator in GitHub and recorded as a deviation.

ServiceNow and Jira: OPEN (not built).

What closes it: the executor defect fixed, the `alerting` role and ticket settings on the deployment, a private test repository with a narrowly scoped token as a vault secret, and two people for the approval.
