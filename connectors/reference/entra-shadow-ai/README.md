# neurosphere-connector-entra-shadow-ai

Read-only estate connector for kind `entra_shadow_ai` (PRP-126). It reports sign-ins to, and consent
grants for, known AI applications in the customer's Entra tenant, as counts per application and UTC
day. The `detections` role turns those counts into advisory `shadow_ai_finding` recommendations,
one per application that is not sanctioned.

Verified sources, permissions, licence, retention and cloud availability:
`docs/connectors/verification/entra-shadow-ai.md`.

## What it sees

- Sign-ins (Microsoft Graph v1.0 `auditLogs/signIns`, `AuditLog.Read.All`): interactive sign-ins and
  successful federated sign-ins only. Non-interactive and service principal sign-ins are not in that
  list and are not claimed. Only successful sign-ins are counted.
- Consent grants (Graph v1.0, the known application's service principal and its delegated
  permission grants, `Directory.Read.All`): admin grants (`AllPrincipals`) and user grants
  (`Principal`), as a snapshot per run.
- Commercial (`graph.microsoft.com`) and Government US Gov L4 (`graph.microsoft.us`). A Government
  deployment never calls the Commercial host.

## What it does not see

- Cloud-app discovery (Defender for Cloud Apps): documented only on Graph beta, which Microsoft does
  not support in production. Not built; it shows as `not_collected` on every finding.
- Applications that are not on the known list, what anyone typed into an application, and whether a
  sign-in was AI use at all. A finding says "sign-ins to an application on the known list".
- Anything older than 6 days. Entra ID Free keeps sign-ins 7 days (P1 and P2 keep 30); the connector
  stays a day inside the Free window whatever the licence, and expired data cannot be recovered.

## Privacy position

People are never stored, not even as pseudonyms. The person fields of a sign-in (user id, UPN,
display name, IP address, location, device) are not modelled; the user id and the grant principal id
become hashes with a key that exists for one run only, used to count distinct people, and are gone
when the run ends. A day with fewer than `min_users_reported` people (default 5, floor 2) for an
application is stored only as "fewer than N", with its sign-in count withheld.

## Settings

| Setting | Meaning |
|---|---|
| `sign_ins_enabled` | Read sign-ins (default on) |
| `consent_enabled` | Read consent grants (default on) |
| `min_users_reported` | Small-group threshold, 2 to 1000 (default 5) |
| `known_apps_add` | Comma-separated `key=application id` pairs added to the list (at most 20) |
| `known_apps_exclude` | Comma-separated keys or application ids to ignore (at most 50) |

The credential is a managed identity of a read-only application the operator creates and
admin-consents with the two permissions above. No write permission is needed or accepted.

## Editing the known application list

`neurosphere_connector_entra_shadow_ai/known_ai_apps.yaml` ships with the package. Each entry needs
`key` (lowercase letters, digits, `.` and `-`), `name`, `category`, `app_id` exactly as the source
page prints it, `source_url` and `retrieved`; the loader refuses an entry without a source and a
date. Add only ids you can cite. A customer's own additions go in the `known_apps_add` setting.

Sanctioning is done in the detections role, not here: `NS_WORKER_DETECT_SHADOW_AI_APPROVED_APPS`
lists approved application ids, and a catalog entity with an `entra` alias (`external_id` or
`source_native_id`) equal to the application id is sanctioned too. An exclusion here stops new
counts; its older reports age out of the rule's window (`NS_WORKER_DETECT_SHADOW_AI_WINDOW_DAYS`,
default 30). Approving an application stops its finding on the next run.

## Live check

`python -m neurosphere_connector_entra_shadow_ai.live_check` refuses unless `NS_LIVE_APPROVED=1`,
`--tenant`, `--operator` and `--aggregates-only yes` are given, and then prints the OPEN checklist.
It makes no call itself. The live run is handed to PRP-136.
