# Alert rules and incidents

Status date: 2026-12-20. This runbook covers PRP-132. Everything here is built and tested against
in-memory stores, a local webhook receiver and synthetic data. The hosted incident pages have not
been walked yet: that is OPEN until a hosted run (PRP-109 or PRP-136) shows them.

An alert rule watches one governance signal source in one domain. When enough matching signals
arrive inside the rule's window, the `alerting` worker opens an incident, which a person then
owns until they resolve it. Repeats of the same signal land on the open
incident's timeline instead of opening another one.

## Signal sources

| Source | Reads | A signal is | Severity hint |
|---|---|---|---|
| `policy_violation` | open PRP-105 violations of the rule's domain | one violation occurrence seen inside the window | the violation's severity |
| `budget_threshold` | the domain's stored budgets, evaluated against the cost ledger (PRP-115) | the highest threshold a budget crossed this period | 100 % or more critical, 80 % or more high, else medium |
| `recommendation` | `cost_spike`, `latency_degradation` and `error_rate_degradation` recommendations of the domain | one recommendation created inside the window | medium |
| `control_failure` | the compliance summary word per control | a control whose word worsened since the last pass | `no_evidence` high, `evidence_partial` medium |

Every source reads only the rule's customer and domain partition, and every record is checked
again before it becomes a signal: a record of another domain, customer or cloud is dropped. A
signal carries ids, a severity and a time. No amount, title, prompt, comment or other field of
the source record is copied.

The `control_failure` source is not wired in the worker yet (the evidence bundle needs the API's
evidence sources). A rule on it is skipped with `signal_source_not_wired`. The contract's
`capture_failure` source is refused when a rule is saved (`alert_rule_source_not_supported`).

## Grouping and cooldown

There is one open incident per rule and subject (the violation's subject, the budget, the
recommendation's first subject or the control). While it is open, acknowledged or mitigated:

- a new signal for the same subject raises `signal_count`, moves `last_signal_at` and appends a
  `signal_repeated` entry. The first 50 repeats get one entry each; after that one summary entry
  keeps the running count;
- when the source stops reporting the subject, the timeline records `signal_cleared` once. That
  never resolves the incident: a person does.

After a person resolves an incident, nothing opens for that rule and subject until
`cooldown_minutes` (default 15, at least 1) have passed. A signal seen after the resolve then opens
a new incident that names the previous one in `previous_incident_id`.

Two workers evaluating the same rule open one incident: the (rule, subject) group document is
created create-only and moved under its ETag, and incident ids are derived from it. A worker that
crashes after opening an incident and before notifying re-publishes on its next pass with the
same dedup key, and the outbox delivers once.

## Who can do what

| Action | Needs |
|---|---|
| List and open incidents | `data.read` on the incident's domain |
| Acknowledge, assign, comment, resolve, reopen | `incident.manage` on the incident's domain (Domain Steward only; Admin does not hold it) |
| Create, change and disable alert rules | `config.manage` on the customer control domain (the same check as the notification admin) |

Every change is re-checked when it runs, needs `If-Match` with the incident's current ETag and is
audited with ids and reason codes only. A comment is plain text of at most 2000 characters; it is
stored on the timeline and never in an audit record. The assignee must be a person who can read
the incident's domain at that moment. An incident id outside your domains answers 404 and the
attempt is recorded.

Lifecycle: `open` to `acknowledged` to `resolved`, `open` straight to `resolved`, and `reopen`
back to `open`. A resolved incident refuses every change but reopen (409 `incident_resolved`);
any other move it does not allow is 409 `incident_illegal_transition`. Reopen works only on the
newest incident of its rule and subject: once a newer one has opened after the cooldown, reopening
the older one is 409 `incident_superseded` (work on the newer incident instead).

## Using the pages

Open Incidents in the Governance section. Filter by status, severity and source; the selected
domain narrows the list. Open an incident to see its evidence ids, affected entities, owner,
tickets and timeline. A steward also gets the status buttons and the assign and comment forms.

The Alert rules link on the incident list opens the rule page. A customer-level admin creates a
rule (id, name, domain, source, lowest signal severity, incident severity, signals needed, window,
cooldown) and disables rules there. Rules are versioned and disabled, never deleted; at most 200
per customer.

On the map, the incident view of a failing node shows a link to its open incident, if there is
one. The incident links back to the domain map and to each affected entity's catalog entry. No
incident data is copied into the map.

## Notifications

Incidents publish PRP-110's event classes through the PRP-107 notification service:

- `incident_opened` when the worker opens an incident (rules with `notify_and_open_incident`);
- `incident_status_changed` on acknowledge, resolve and reopen.

Who hears about it is decided by notification subscriptions on those classes, scoped to the
incident's domain; a rule carries no addresses. A message holds the incident's id, its domain,
its severity, a title built from a fixed template (source and rule id, never an entity title) and
a link to the incident page. A 2xx answer from a receiver means the message was accepted, not
that a person read it.

There is no paging, on-call schedule, phone or SMS delivery, and nothing is remediated
automatically: a fix is a proposed action through the executor, and a person resolves the
incident.

## Operator settings

| Setting | Default | Meaning |
|---|---|---|
| `NS_WORKER_ROLES` contains `alerting` | off | runs the evaluator in the worker |
| `NS_ALERTING_INTERVAL_SECONDS` | `60` | seconds between passes, 30 to 3600 |
| `NS_INCIDENTS_ENABLED` | `true` | API component `incidents`; false answers `available: false` |
| `NS_INCIDENTS_BACKEND` | `cosmos` | `memory` only under `NS_ENV=local` |

The stores are the `alert_rules` and `incidents` containers that PRP-127 declared. With no rules,
or with the role off, nothing is read and nothing is written.

## Tests

- `uv run pytest -q packages/core/tests/incidents`
- `uv run pytest -q services/workers/neurosphere_workers/alerting`
- `uv run pytest -q services/api/tests/incidents_api`
- `uv run pytest -q tests/security/authz/test_incident_access.py`
- `uv run pytest -q tests/integration/incidents`

## Tickets

An incident can be handed to GitHub Issues through the action executor (PRP-133). ServiceNow
and Jira are listed but not built; the reasons are in
`docs/connectors/verification/servicenow.md` and `docs/connectors/verification/jira.md`.

What a ticket holds: the incident id, severity, status and domain, the alert rule id and name,
the evidence link kinds and refs, the affected entity ids the requester can see (others are
counted, not named), the pseudonymous owner id, a link back to the incident and a visible marker
line. It never holds a comment, captured content, a person's name or a secret. A rule name or
incident title that looks like a secret, a card number or an e-mail address stops the request
(`ticket_body_rejected`); the text is not echoed anywhere.

Who does what:

1. A domain steward (`incident.manage` and `action.propose` on the incident's domain) opens the
   incident, presses "Create ticket", reads the exact ticket and presses "Request ticket". This
   drafts a `ticket_create` action. The generic action route, the copilot and MCP cannot draft
   one (`governed_route_required`).
2. The requester validates and confirms it on the action page; the confirmation binds the exact
   title and body.
3. Someone else with `action.approve` on the domain approves it. The requester cannot approve
   their own ticket, whatever the stored review policy says.
4. The executor worker creates the issue, records its number, reads it back by number and
   compares title, body and state. A missing or changed issue is a failure, not a success.
5. Back on the incident, "Record on incident" adds the ticket link and a timeline entry.

Undo closes the issue with a comment saying it was created in error. NeuroSphere never deletes
an issue.

Use a private repository: an issue can notify watchers, and a public repository shows it to
anyone. Give NeuroSphere a GitHub App installation (or, for a trial, a fine-grained token)
limited to that one repository with Issues read and write. Store the token in Key Vault and set
only its reference.

| Setting | Default | Meaning |
|---|---|---|
| `NS_TICKETS_GITHUB_ENABLED` | `false` | registers the `github-issues` write target |
| `NS_TICKETS_GITHUB_REPOSITORY` | unset | the one repository, `owner/name` |
| `NS_TICKETS_GITHUB_HOST` | `api.github.com` | API host only: `api.github.com`, `api.<subdomain>.ghe.com`, or a GitHub Enterprise Server host |
| `NS_TICKETS_GITHUB_ENTERPRISE_SERVER` | `false` | `true` when the host is GitHub Enterprise Server (base path `/api/v3`) |
| `NS_TICKETS_GITHUB_CREDENTIAL_URI` | unset | Key Vault secret identifier of the token, on the deployment's own vault host |
| `NS_TICKETS_CONSOLE_URL` | unset | console origin for the link in the ticket (`https://host`); unset gives a console path |

Set them on both the API and the executor worker. Government deployments never register the
target (`ticket_host_outside_cloud`). A missing or wrong setting is logged with a reason code and
the incident page says why tickets are not available.

A lost response after the create call does not create a second issue: the executor never
repeats an apply, and verify looks the issue up by its marker. If GitHub search has not indexed
it yet, the action fails with `apply_not_observed` for an operator to check; look for the marker
line in the repository before retrying.

Tests:

- `uv run pytest -q connectors/reference/github-issues packages/core/tests/incident_ticketing`
- `uv run pytest -q services/api/tests/incident_tickets_api`
- `uv run pytest -q tests/security/authz/test_ticket_create_access.py`
