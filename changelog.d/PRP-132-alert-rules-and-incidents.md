### Added
- Alert rules over four signal sources (policy violations, budget threshold crossings, anomaly recommendations, control-evidence worsening) and incidents grouped one per rule and subject, with a bounded timeline, a cooldown before a linked new incident and `signal_cleared` that never resolves (PRP-132).
- Worker role `alerting` (`NS_ALERTING_INTERVAL_SECONDS`, default 60), which publishes `incident_opened` through the notification outbox with a fixed dedup key, so a crash before publishing delivers once (PRP-132).
- Routes `/api/v1/incidents` (list with status, severity, domain, source and entity filters; detail with timeline; acknowledge, assign, comment, resolve, reopen with `If-Match`) and `/api/v1/admin/alert-rules` (customer-level `config.manage`; create, read, update, disable), and the optional API component `incidents` (`NS_INCIDENTS_ENABLED`, `NS_INCIDENTS_BACKEND`) (PRP-132).
- Permission `incident.manage`, held by Domain Steward only; Admin does not hold it (PRP-132).
- Console pages `/incidents`, `/incidents/detail` and `/incidents/rules`, and a link from the map's incident view to a node's open incident (PRP-132).
