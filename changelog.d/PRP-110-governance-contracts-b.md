### Added
- Contracts for the next governance features (PRP-110, PR #532): agent run-as identities and entitlements, customer labels and label mappings, lineage export, assistant usage reports, AI system register with risk tier, impact assessment and attestation, model and agent cards, safety evaluation records, CI registration checks, alert rules, incidents and ticket references. These are shapes only: no page, route, worker or connector uses them yet.
- Two connector write actions (`lineage_push`, `ticket_create`), three recommendation kinds, nine notification event classes and the policy rule kind `identity_entitlement`. A policy with that rule kind can be saved as a draft but not published until the rule is built.

### Changed
- The catalog entity type filter accepts all 15 entity types, and a notification subscription can select all 25 event classes.
