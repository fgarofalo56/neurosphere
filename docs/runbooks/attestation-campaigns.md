# Owner re-attestation campaigns

Status date: 2026-12-20. This runbook covers PRP-130. Everything here is built and tested against
in-memory stores, a local notification sink and synthetic data. A reminder delivered to a real Teams
or webhook channel is PRP-107's gate, and a hosted campaign run is OPEN until an operator runs one.

A campaign asks the accountable person of each agent (or of each owner record) for one statement by
a due date. A worker creates one obligation per subject, sends reminders, marks late ones overdue and
sends the non-responses to a review. An attested obligation never changes again. A statement records
that a person said something on a date. It is not a finding that the agent is in good standing.

## The two kinds

| Kind | Subject | Statements | Who attests |
|---|---|---|---|
| `agent_attestation` | an active agent in the campaign's domain | `still_owned`, `still_needed`, `config_reviewed`, `retire_requested` | a person owner linked by an `owned_by` edge; a `catalog.curate` holder when an owner is a group, team or service principal |
| `owner_recertification` | an active owner record | `still_owned`, `retire_requested` | the person the owner record names, or a `catalog.curate` holder |

A subject with no active owner has nobody accountable: nobody can attest it (`attestation_no_accountable_owner`),
and the `required_owner` policy rule is the way to find those. The campaign never picks a subject
outside its own domain, and a subject is picked only when it is `active` and carries one of the
selector tags (no tags selects every active one).

## Lifecycle of a campaign

A steward (or an admin, in the admin's own domains) creates a campaign as a draft with a first due
date, an optional cadence in days, reminder offsets (days before the due date), the days after which
an overdue obligation goes to review, and for owner recertification the days the new `recertify_by`
window lasts. Activating needs a first due date in the future. Closing stops reminders and new
obligations; it changes no obligation. Every change needs `If-Match`.

With a cadence, cycle 1 opens at activation and cycle `k` opens when cycle `k-1` falls due. Each
cycle has its own obligations, ids and reminders.

## What the worker does

The `attestation` role (`NS_WORKER_ROLES` must list it) runs every `NS_ATTESTATION_INTERVAL_SECONDS`
in the worker's own derived scope. It never looks outside the domains that scope holds.

1. For each active campaign it creates one `pending` obligation per selected subject. The id is a
   hash of customer, domain, campaign, subject and cycle, and the write is create-only, so a rerun
   or a second worker creates nothing new and a failed write leaves nothing that blocks a retry.
2. A reminder goes out once per obligation, cycle and offset (`attestation_due`). Past the due date
   the obligation becomes `overdue` with one `attestation_overdue` event at higher severity. Notices
   are published before the write that records them and de-duplicate on a key, so a crash resends
   harmlessly and never loses one.
3. After the escalation days, one HITL item of kind `recommendation` with action kind
   `attestation_overdue_review` opens for each overdue obligation (owner decision GD-47). Its
   subject is the obligation. The item id is derived from the obligation, so a lost write is healed
   by adopting that same item, and a different item under that id is ignored. The accountable
   people are recorded as makers, so HITL refuses them as reviewers.
4. An approved review of exactly that obligation records it `waived`: the gap stays on record,
   reminders stop, and nothing is marked attested. A rejected or expired review leaves it `overdue`.
   An approval by an accountable person is refused when applied (`self_review_refused`). Waiving
   does not satisfy the `required_attestation` policy rule (owner decision GD-37): only a PRP-105
   exception does.
5. For 30 days after an attestation it heals what the API leaves to the worker. An owner record
   attested `still_owned` gets `recertified_at` and `recertify_by` so the existing ownership
   evidence reports it; the write is skipped when the owner is not active or already newer. A
   `retire_requested` statement opens one review (`attestation_retire_review`) and one notice. It
   changes no lifecycle: deprecating an agent stays with the existing deprecate path.

A tick stops at `NS_ATTESTATION_SUBJECT_BUDGET` obligations or `NS_ATTESTATION_TIME_BUDGET_SECONDS`
seconds and says why in its log line; the next tick continues.

## Who may attest, and what is refused

- The attestor is always the signed-in person. A body that names one is a 422.
- The owners are read from the catalog with the caller's own scope at attest time. A viewer who is
  not an owner, a steward of a person-owned agent, an admin and an auditor all get 403 with a
  recorded denial. Admin has no extra path.
- The maker of an agent (the person who recorded its first catalog revision) cannot be the only one
  to attest it while another owner exists (`maker_cannot_self_attest`). This rule needs the catalog
  revision store (`catalog_revisions`); without it the maker is unknown and the rule cannot apply.
- An obligation id from another domain or customer is the same 404 as a missing one, with a
  recorded denial. Lists show the path domain only.
- An attested or waived record is sealed: a second attestation, or a retry after a lost write, is
  409 `attestation_sealed` and writes nothing. A correction is a new record
  (`correct: true`) whose evidence ids name the earlier one.
- Immutability here is application-level plus audit: the stores have no delete and refuse any
  replace of a sealed record, and every transition is an audit record. It is not WORM storage.

## Notifications

Reminders go to the PRP-107 subscriptions of the obligation's domain, which are addressed to groups,
not to a person. The owner's own list is the console page My attestations. A notice holds the
obligation id, a fixed title, a severity and a link; never an owner name, a campaign title or a
statement. A retirement request has no event class of its own in the contracts yet and uses
`approval_requested` with a fixed title (a follow-up).

## Evidence for an auditor

`GET /api/v1/catalog/attestations/domains/{domain}/campaigns/{id}/evidence` needs `evidence.read`
in the domain. It returns counts by status and one row per obligation (attestation id, kind,
status, cycle, due and attested times, statement code, pseudonymous attestor id) with a SHA-256 of
the canonical bytes. It carries no names, notes or titles, no verdict and no percentage.

## Policy rule

A published PRP-105 policy can carry a `required_attestation` rule with `attestation_kind` and
`max_age_days`. A subject without an `attested` record of that kind inside the window has an open
violation, with the subject and the latest record as evidence ids. Attesting resolves it on the
next run. The rule reads only the policy's own domains. With no Cosmos client the kind reports
`evaluator_unavailable` as designed, and an unreadable store fails the rule instead of reading as
attested.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `NS_ATTESTATION_ENABLED` | `true` | API component `attestation`; false answers `available: false` on the lists and 503 elsewhere |
| `NS_ATTESTATION_BACKEND` | `cosmos` | `memory` only under `NS_ENV=local` |
| `NS_ATTESTATION_INTERVAL_SECONDS` | `900` | worker interval, 30 to 86400 |
| `NS_ATTESTATION_SUBJECT_BUDGET` | `2000` | obligations and subjects one tick may examine |
| `NS_ATTESTATION_TIME_BUDGET_SECONDS` | `120` | seconds one tick may take |

An unknown `NS_ATTESTATION_*` name or an invalid value refuses the worker role
(`attestation_setting_unknown`, `attestation_setting_invalid`). Add `attestation` to
`NS_WORKER_ROLES` to run the worker; the Helm chart keeps workers idle unless `workers.roles` is set.

## Known limits

- The owner stamp is written by the worker and does not append a catalog revision (the worker has
  no revision store); the audit record `attestation.owner_stamp` names it.
- One review per obligation: a review that expires or is rejected is not reopened.
- The stamp and retire-review heals look at the newest 200 attested records of a domain for 30 days.
- Lifecycle-engine registration of the attestation data class is a follow-up with PRP-83; records
  are retained (the containers have no TTL).
