# Model and agent cards, and safety-evaluation records

Status date: 2026-12-21. This runbook covers PRP-131. Everything here is built and tested against
in-memory stores, a fake Cosmos container and synthetic data. The hosted card page has not been
walked yet: that is OPEN until a hosted run shows it.

## What a card is

A card is a table generated on demand for one agent version or one model deployment. One row per
field. Each row names where its value came from (catalog, evaluation, safety record, policy or risk
register) and links to that record, or says "not recorded". Nobody types into a card, and nothing
is stored: the card is rebuilt from current facts on every request.

Every card and every export carries this line:

"This card lists recorded facts. NeuroSphere does not assess, certify or guarantee safety,
compliance or fitness for use."

A card shows what your organization recorded, how, and when. It does not say whether an agent is
good enough for anything. Two rows hold text your own people wrote (the agent description and the
intended use from the AI system register); the page and the export mark them as customer-authored.

Reading rules:

- A risk tier reads "recorded by <person> on <date> against questionnaire <id> <version>: <tier>".
- An evaluation row always shows the judge, calibration state and uncertainty next to the value.
  A dimension that was not scored reads "not scored", never 0.
- A severity count the tool did not report reads "not reported". A pass flag the tool did not
  report reads "pass flag not reported".
- An agent id on the agent route resolves to the agent's current version and the card says so. If
  there is no current version you can read, the version rows are "not recorded".

## Scope

Each source is read with your own access, never a service identity. A fact you cannot read shows as
"not recorded", the same as a fact that is not there. When a whole source is closed to you by
permission (no risk read, or no policy read, in the domain) the card carries the scope note
`source_scope_limited`. The note comes from your permissions only, so it says nothing about
whether a hidden record exists. The export hash covers only what you are shown.

Lists are bounded (200 relations, 500 evaluation results, 200 policy violations). When a bound is
hit the card adds a `truncated_*` row instead of presenting a partial list as complete.

## The hash

`export_sha256` is the SHA-256 of the canonical JSON of the card kind, subject, template version,
fields and scope note. The generation time is not part of it. The same stored facts give the same
hash; a new approval, evaluation or safety record changes it, so a later difference is detectable.
The exported Markdown prints the same hash.

## Permissions

| Action | Route | Permission |
|---|---|---|
| Read a card | `GET /api/v1/cards/domains/{domain}/agent-versions/{id}`, `.../model-deployments/{id}` | `data.read` |
| Export a card | the same paths with `exports/` before the kind, `?format=json` or `markdown` | `data.export` |
| List safety records | `GET /api/v1/evaluation/safety/domains/{domain}/subjects/{subject}/records` | `data.read` |
| Record a result | `POST` on the same path, and `.../records/from-evaluation/{evaluation_id}` | `catalog.curate` |

Viewers, auditors, admins, stewards of other domains and users whose assignment has expired are
refused with 403 and the refusal is recorded. The permission is checked before the subject or
evaluation is looked up, so a refused caller learns nothing about what exists. A subject that is
missing, outside your scope, in another domain or of the wrong kind is one 404.

Every export writes one `card.export` audit record before the body is returned. It holds the
subject id, card id, hash, format and template version only. If the audit store cannot take the
record the export is refused (503 `audit_unavailable`).

## Recording a safety evaluation

The product records results from tools you ran. It does not run attacks, grade them or certify
anything. A record says who recorded it, when the evaluation was performed, the method, the dataset,
the finding counts per severity and where the evidence lives.

A request holds only: an idempotency key, a method, the time performed, attack category tokens
(lowercase, at most 32), an optional tool token, an optional pseudonymous person id, counts per
severity, an optional pass flag, evidence pointers, an optional SHA-256 of the imported report and
an optional dataset id and version. There is no text field. Sending `prompt`, `output`, `notes` or
any other property is refused.

- `recorded_by` and `recorded_at` are set by the server.
- A count you leave out is `null` (not reported), never 0. `passed` is `null` unless you send the
  flag the tool gave.
- Evidence pointers are one of: an https location without query string, fragment or user
  information; `evaluation:<id>`; `dataset:<id>@<version>`; a canonical id; or an opaque artifact
  id (at most 128 characters, no colon). Anything with a space, a control character or a credential
  shape is refused, and the refusal never repeats the value.
- The idempotency key (16 to 128 characters) scopes to you: the record id covers customer, domain,
  subject, your principal and the key. Posting the same body again returns the stored record (200)
  and changes nothing. The same key with another body is 409 `safety_record_conflict`.

### From an evaluation result

`POST .../records/from-evaluation/{evaluation_id}` builds a record with origin `internal`, method
`content_safety_eval`, the dataset id and version and a pointer to the evaluation. It copies no
score. The evaluation must be in the same domain, for the same subject, and have a safety score
dimension (the dimension may be "not scored"). A repeat call by the same person is a no-op.

### The dataset convention

A record names its dataset in `dataset` (id and version). A pointer `dataset:<id>@<version>` in the
evidence list says the same thing in a form other tools can read.

## Settings

| Variable | Default | Effect |
|---|---|---|
| `NS_CARDS_ENABLED` | `true` | `false` turns both components off (`setting_off`): record listing answers `available: false`, writes and cards answer 503 with the reason |
| `NS_CARDS_BACKEND` | `cosmos` | `memory` only under `NS_ENV=local` |

Readiness shows two optional components, `safety_evaluations` and `cards`. Without a catalog both
are disabled (`catalog_unavailable`); without an audit store the records are disabled and cards
still build, without the safety rows. If Cosmos is unavailable the records report disabled with the
port's reason code and the rest of the app boots. The container `safety_evaluation_records` must
exist in infrastructure before hosted use (compose export and demo Bicep carry it).

## Not built

Running red-team or safety tests, grading or scoring them, free-text card sections, storing attack
prompts, outputs or findings text, vendor report parsers, a safety evidence requirement in the
approval gate or the CI check (they may read `SafetyEvaluationReader`), PDF export. The PostgreSQL
store for the new container follows with PRP-90 and PRP-91; the table is migrated, the adapter is
not.
