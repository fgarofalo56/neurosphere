### Added
- A read-only Entra shadow-AI connector (Microsoft Graph v1.0, Commercial and US Gov L4): per known AI application and UTC day, successful sign-in counts, distinct-user counts and consent-grant counts by admin or user consent, from a dated, cited known-application list plus customer additions and exclusions (PRP-126).
- The `detect.shadow_ai_identity` rule in the detections role (`NS_WORKER_DETECT_SHADOW_AI_*`): one advisory `shadow_ai_finding` per unsanctioned application with its evidence window, first and last day seen, counts, and which sources answered. Approved application ids and catalog aliases sanction an application. The recommendations list and page can filter on the kind (PRP-126).

### Security
- No person identifier is stored or shown, not even a pseudonym: person fields are never modelled, user and principal ids become per-run hashes used only to count, groups under `min_users_reported` (default 5) show only as "fewer than N", and only GET is sent (PRP-126).
- Cloud-app discovery from Defender for Cloud Apps is not built: its API is Graph beta only (PRP-126).
