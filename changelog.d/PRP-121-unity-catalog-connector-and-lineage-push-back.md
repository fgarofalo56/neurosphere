### Added
- A read-only Databricks Unity Catalog connector (Commercial only): governed tags, `class.*` classifications and table lineage through fixed Statement Execution queries over system tables, feeding the Customer labels page (PRP-121).
- Lineage export routes under `/api/v1/catalog/lineage-export` that preview and draft a `lineage_push` intent carrying NeuroSphere's agent-to-data lineage, and a "Propose lineage push" panel on the Customer labels page (PRP-121).
- A Unity Catalog lineage push write connector with dry run, read-back verify and rollback of its own objects only. No target is registered yet (`NS_LINEAGE_PUSH_ENABLED` off; Unity lineage REST unverified), so intents stay advisory. Purview lineage push is not built (retiring) (PRP-121).

### Security
- `lineage_push` always needs approval by someone other than the requester and can be drafted only through its own route; Government never registers a push target (PRP-121).
