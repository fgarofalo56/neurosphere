### Added
- A read-only GitHub Copilot connector (github.com, Commercial only): organization seat counts and daily usage aggregates from the Copilot metrics report API, emitted as usage reports. Audit events are not built. Cursor stays a recorded gap: no official, non-redirected admin API documentation was found (PRP-123).

### Security
- The connector keeps no login, name, email, team, editor or content: undeclared payload fields are dropped at parse time, assignee ids are pseudonymised before use, report download links are fetched only from GitHub-owned https hosts without the token, and every output passes a content guard (PRP-123).
