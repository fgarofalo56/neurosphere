# AI system register, recorded risk tiers and impact assessments

Status date: 2026-12-19. This runbook covers PRP-127. Everything here is built and tested against
in-memory stores and synthetic data. The hosted register page has not been walked yet: that is OPEN
until a hosted run (PRP-109 or PRP-136) shows it.

The register is your organization's record. It holds three kinds of document:

- an AI system: a named group of agents, agent versions and model deployments from the catalog,
  with owners and an intended use that your people wrote;
- a risk tier determination: the tier a person in your organization recorded for one system, with
  the questionnaire answers that person gave as evidence;
- an impact assessment: a versioned document your people wrote, which a second person reviews.

## The wording rule

NeuroSphere never computes a tier, never suggests one and never states what a system is. A tier
appears in the console, the API and this documentation in one form only:

"Recorded as High by p-1a2b3c4d5e6f… on 2026-12-01"

That sentence names the person (by pseudonymous id) and the date. It reports a decision your
organization made; it is not a legal classification and it says nothing about your obligations
under any framework. An approved assessment means a reviewer other than the author approved that
version. It is not a certificate.

The tier tokens (`prohibited`, `high`, `limited`, `minimal`, `not_determined`) are placeholders
from the risk contract. Framework-specific vocabularies arrive with PRP-128.

## Who can do what

| Role | `risk.read` | `risk.manage` |
|---|---|---|
| Viewer, Analyst, Security auditor | yes | no |
| Domain steward | yes | yes |
| Admin | yes | yes |

Every call is checked against the domain in the path. Admins usually draft; stewards review,
because reviewing an assessment needs `catalog.curate` in the domain (the HITL insight policy). The
author of a version can never decide its review, whatever role they hold.

## Using the register

Open **AI system register** in the Governance section and pick a domain.

1. Add a system: give it an id (lowercase), a name, and the catalog ids of its members, one per
   line. Every member must be an agent, agent version or model deployment that you can see in the
   same domain. Any other id is refused with `member_not_visible`, and the answer is the same
   whether the id is missing or hidden from you.
2. Register it: a new system is a draft until someone with `risk.manage` registers it.
3. Record a determination: answer every required question (Unknown is an allowed answer), choose
   the tier your organization decided, and save. The person is taken from your sign-in. A new
   determination becomes the current one; earlier ones stay in the history unchanged.
4. Start an impact assessment: write each section and list the control ids it addresses. Control
   ids are checked against the shipped control library; an unknown id is refused with
   `unknown_control_id`.
5. Submit the version for review. Only its author can submit. The review appears in the review
   queue as a `recommendation` item with action kind `impact_assessment_review`.
6. A reviewer approves or rejects it there. The next time anyone opens the system, the outcome is
   applied: an approval seals the version, a rejection returns it with the reviewer's reason. To
   change a sealed or returned version, start the next version; when that one is approved, the
   earlier approved version is marked replaced.

Retiring a system changes the register entry only. The members stay in the catalog as they are.

## API

All routes are under `/api/v1/risk`. Every change needs `If-Match` with the current ETag: without
it the answer is 422 `precondition_required`, with a stale one 409 `stale_version`.

| Method | Path |
|---|---|
| GET | `/questionnaires/{template_id}` |
| GET, POST | `/domains/{domain}/systems` |
| GET, PUT | `/domains/{domain}/systems/{system_id}` |
| POST | `/domains/{domain}/systems/{system_id}/register` and `.../retire` |
| GET, POST | `/domains/{domain}/systems/{system_id}/determinations` |
| GET, POST | `/domains/{domain}/systems/{system_id}/assessments` |
| GET, PUT | `.../assessments/{assessment_id}/versions/{version}` |
| POST | `.../assessments/{assessment_id}/versions/{version}/submit` |

A record id that is not in the path domain answers 404, and a denial is written to the domain's
audit chain. Audit records carry ids and reason codes only. Intended-use text, answer notes and
section narratives are never written to an audit record or a log line.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `NS_RISK_REGISTER_ENABLED` | `true` | `false` switches the register off; the systems list then answers 200 with `available: false` |
| `NS_RISK_REGISTER_BACKEND` | `cosmos` | `memory` is accepted only when `NS_ENV=local` |

The component is `risk_register` in `/api/v1/admin/system/status`. Reason codes when it is off:
`setting_off`, `audit_unavailable`, `catalog_unavailable`, `risk_memory_not_local`,
`risk_settings_invalid`, or the Cosmos port's own code (for example `cosmos_unconfigured`).

## Storage

PRP-127 declares seven Cosmos containers, all partitioned by `/customer_id` and `/domain_id` with no
default time to live:

| Container | Used by |
|---|---|
| `ai_systems` | the register (this PRP) |
| `risk_determinations` | the register; append-only |
| `impact_assessments` | the register; one document per version |
| `alert_rules`, `incidents` | PRP-132 |
| `attestations`, `attestation_campaigns` | PRP-130 |

The containers come from the stores registry, so the demo Bicep and the local emulator create them.
A hosted deployment needs the infrastructure step applied before the API starts with the register
on. The API never creates a container outside `NS_ENV=local`.

## What is not built

No questionnaire or template editor, no suggested tiers, no framework identifiers (PRP-128), no CI
gate (PRP-129), no attestations (PRP-130), no cards (PRP-131), no incident logic (PRP-132).
