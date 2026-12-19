### Added
- A read-only Microsoft 365 Copilot connector (Commercial only): usage and adoption aggregates from the Graph v1.0 Copilot usage report and interaction counts from the Office 365 Management Activity API `Audit.General` feed, emitted as usage reports. Copilot Studio agent inventory is not built (the documented API is delegated-user only) (PRP-122).

### Security
- The connector keeps no per-user, file, thread, agent or text data: undeclared payload fields are dropped at parse time, user ids are pseudonymised before use, and every output passes a content guard (PRP-122).
