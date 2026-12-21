# Chargeback, showback and product metrics

Status date: 2026-12-21. This runbook covers PRP-134. Everything here is built and tested against
in-memory stores, a fake Cosmos container, the mock API and synthetic data. Nothing has been read
on a hosted deployment yet: that is OPEN until a hosted run shows the two pages with real usage.

## Who spent it: the Chargeback page

The Chargeback page (Cost & usage, next to Forecast) groups the cost ledger of the selected domain
by cost center. A cost center is a value seen on ledger entries; there is no master list, so a cost
center with no spend in the window is not listed.

Two views, chosen with the View switch:

- Showback counts every entry in the window. Each amount is the entry's authoritative amount and
  is labelled estimated or invoiced. The two sit in separate columns and are never added.
- Chargeback counts only entries whose authoritative amount is invoiced and whose billing period
  has ended before today. Estimated entries, invoiced entries whose period is still open, invoiced
  entries with no period end, and entries with no amount yet are listed as pending invoice, beside
  the figures and never in them.

The owner decided these two rules on 2026-11-16. The finance owner may want a different close rule;
the rule is one function in `neurosphere_core.finops.chargeback.modes`.

Reading the page:

- The unallocated row holds entries with no cost center and entries whose observations name
  different cost centers. The ledger stores one empty value for both, so the page cannot tell them
  apart and says so. The row is listed first when it is more than a tenth of the known amount.
- Allocation coverage is the share of the known amount that sits in named cost centers. With no
  known amount it reads "not measurable", never 0.
- Every total says how many of its entries have an amount. A total is never called complete while
  an entry without an amount is in it, while the scan was cut at the entry cap, or, in chargeback
  mode, while pending entries exist.
- One currency per view. Entries in other currencies are counted by currency under the totals so
  the gap is visible. Entries whose currency cannot be told count as unknown in the row they sit in.
- Money is a decimal string end to end. Unknown is empty or the word unknown, never 0.

The by-agent table lists usage per agent (events and known token counts) from the hourly
aggregates, at most the last 14 days of the window. It does not show cost per agent and it is not
split by cost center: the aggregates keep cost per currency and kind for the whole domain, and the
ledger keeps no agent id, so neither store holds both keys. A cross-tab needs a contract and ingest
change and is an owner follow-up.

Export is CSV or JSON, for callers who hold `data.export` on the domain. The file repeats the
window, the view, the currency and the time it was made on every CSV row. Every row also carries
the report-level state: `report_complete`, `truncated`, `cap` and `scanned` (a capped scan is
partial even when a row's own `complete` is true), `allocation_coverage`,
`pending_invoice_entry_count` (chargeback only) and `other_currency_entry_count`. A text cell that a
spreadsheet could read as a formula is prefixed with an apostrophe. The response carries the
SHA-256 of the body in the `X-Content-SHA256` header. Every export writes one audit record
(`finops.chargeback_export`) before the body is returned, with the domain, format, window, view,
currency, row count and the hash bound into its state digest, and no amount. If the audit store
cannot take the record the export fails with 503.

API: `GET /api/v1/finops/chargeback/domains/{domain}/cost-centers` and `.../cost-centers/export`.
Query: `from` and `to` (inclusive dates, at most 366 days, default the last 30), `currency`
(default USD), `mode` (`showback` or `chargeback`), `format` on the export. A window over 366 days
or a reversed window is a 422 (`invalid_window`). A scan past `NS_CHARGEBACK_MAX_ENTRIES` (default
50000) answers `truncated: true` with the cap.

Access: `data.read` on the domain for the view, `data.export` for the export. The permission is
checked before the ledger is read, so a domain the caller cannot read and a domain that does not
exist answer the same 403 and the same denial record. The customer comes from the signed-in
identity; a customer or domain query parameter is ignored.

## Is anyone using it: the Product metrics page

The Product metrics page (Quality group) shows four measures from the original PRD's success
table. Each is a measurement with its numerator, denominator, window, source and a "how this is
measured" note. The original PRD figure is printed as a target. Nothing here is graded: there is no
pass or fail, no colour rule and no word that says a number is good or bad. The data origin label
reads "Synthetic sandbox data" when the deployment says so (`NS_METRICS_DATA_ORIGIN`, default
synthetic under `NS_ENV=local`, else recorded).

For one domain (`data.read`):

- Recommendation acceptance rate: accepts divided by accepts plus rejects, read from the agent
  matcher's metrics (`recommendations.match_metrics`) and not recomputed. No answers gives no
  value, not 0.
- Agent metadata completeness: the catalog completeness numbers (owner, version label, capability
  tags, and all three), for the active agents in the domains the caller can read. A field the
  catalog reports unavailable stays unavailable. The count says the fields are filled in and says
  nothing about whether they are right.

For the customer (customer-level `config.manage`, because usage is not tied to a domain):

- Copilot weekly active users: distinct people who started at least one copilot turn in the last
  complete ISO week, divided by the principals with a role in the policy store, counted when the
  page is read. Service principals are not told apart in the policy document, so the label says
  "principals with a role".
- Copilot answer time: median and 95th percentile of the time from the copilot accepting a question
  to its final event, per complete week, with the sample count and the outcome mix. The PRD target
  compares this with manual search. No manual-search time was ever measured, so that comparison is
  shown as not measurable (`no_baseline`); the page does not claim a reduction.

A block can be `measured`, `insufficient_data` (a group is under the minimum), `unavailable` (with a
reason code such as `usage_disabled`, `copilot_disabled`, `usage_store_unavailable`,
`matcher_disabled`, `catalog_unavailable`, `policy_store_unavailable`) or `not_measurable`. A missing
source degrades only its own block.

## How people stay pseudonymous

The copilot records two kinds of document in the `product_usage` container, partitioned by
customer, each with its own expiry (default 120 days, `NS_METRICS_USAGE_TTL_DAYS`):

- One active-user document per person per ISO week. Its id is a SHA-256 over customer, ISO week and
  the pseudonymous principal id. The week is part of the input, so one person has a different
  digest every week and cannot be followed across weeks. With `NS_METRICS_DIGEST_SALT` set to an
  operator-held value the digest also mixes it in, so it cannot be recomputed from a principal id
  alone. The digest is only a document id used to count; no route, export or log returns it.
- One anonymous turn document per copilot turn: a random id, the week, the outcome (`done`,
  `abstain`, `denied`, `error`) and the latency. Nothing links it to a person or a conversation.

No principal id, name, email, conversation id or question text is stored, returned, logged or
audited. No route lists or ranks people.

Small groups are withheld. A week with fewer active people than `NS_METRICS_MIN_GROUP` (default 3,
never below 2) shows no count and no ratio. A week with fewer turns than that shows no latency.
Outcome groups under the minimum are folded into "other", so a bucket of one cannot be read off by
subtracting the others from the total. Only complete ISO weeks are reported, so two reads of the
same week cannot be subtracted to see one person arrive. The route takes no filter, so narrowing
the view is not possible.

The hook is one optional object, `app.state.copilot_usage_sink`, read by the copilot router. The
default is none and the copilot behaves exactly as before. When installed it is called at turn
start and at the terminal event with the customer id, the pseudonymous principal id (only to
compute the digest), a random turn id, the terminal event name and the elapsed milliseconds. It
returns at once: the store write is scheduled, bounded to 256 writes in flight and cut at 2
seconds, and a failure is dropped and logged with a reason code. A failing or slow sink changes
neither the stream nor its timing.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `NS_CHARGEBACK_MAX_ENTRIES` | 50000 | entries scanned per chargeback request before it answers `truncated` |
| `NS_METRICS_USAGE_ENABLED` | true | `false` stops recording; the usage blocks say `usage_disabled` |
| `NS_METRICS_USAGE_TTL_DAYS` | 120 | lifetime of usage documents |
| `NS_METRICS_MIN_GROUP` | 3 | groups smaller than this are withheld (floor 2) |
| `NS_METRICS_BACKEND` | cosmos | `memory` only under `NS_ENV=local` |
| `NS_METRICS_DATA_ORIGIN` | auto | `synthetic` or `real`; auto is synthetic under `NS_ENV=local` |
| `NS_METRICS_DIGEST_SALT` | unset | optional operator-held value mixed into the weekly digest |

The `product_metrics` component is optional in the readiness report. It is `disabled` when usage is
off or Cosmos is missing outside local development, and `failed` for invalid settings or the memory
backend outside local development.

## Rollback

Set `NS_METRICS_USAGE_ENABLED=false`: recording stops, the usage blocks report `usage_disabled`, and
documents already written expire by their own expiry. The chargeback routes read existing ledger
and aggregate data and can be removed by reverting the change.

## What is not here

A budget or invoice system, allocation rules that move cost between cost centers, an agent by cost
center cross-tab, per-person or per-team usage, session recording, question text analytics, a
manual-search baseline, pass or fail scoring against the PRD targets, and usage metrics for tools
other than the copilot and the matcher.
