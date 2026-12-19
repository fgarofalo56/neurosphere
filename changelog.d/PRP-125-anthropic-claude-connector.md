### Added
- A read-only Anthropic Claude connector (api.anthropic.com, Commercial only): daily token, request and USD cost aggregates by model from the Usage and Cost Analytics API, workspaces and API keys as observed draft catalog entries, daily organization-level Claude Code aggregates, and opt-in daily Compliance API Activity Feed counts by type (PRP-125).

### Security
- The connector reads no key value or key hint, never groups usage by person, reduces per-actor Claude Code and Activity Feed records to counts in memory (identities only pass the pseudonymizer), never calls a write endpoint or a Compliance API content endpoint, refuses Government configurations before any request, and runs every output through a content guard (PRP-125).
