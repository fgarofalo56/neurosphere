### Added
- Agent SDK `neurosphere-agent` (`connectors/agent-sdk-python`): `init`, `agent_span`, `emit_event`, `verify_connection`, `flush` and `shutdown`; sends OTLP/JSON with the producer bearer token from `NS_AGENT_INGEST_TOKEN`, drops prompt and response attributes before send, and sets the tool, service and MCP identity attributes the edge maps (PRP-79, PR #473).
- The ingest edge accepts `Content-Encoding: gzip` on every ingest route, with bounded streaming decompression capped at `max_body_bytes` (PRP-79, PR #473).
- Quarantine read API `GET /api/v1/admin/quarantine` and `GET /api/v1/admin/quarantine/{doc_id}` for customer-level administrators, bounded by `NS_QUARANTINE_LIST_MAX_BLOBS` and reporting `truncated`; optional readiness component `quarantine_reader` (PRP-79, PR #473).
- Quarantine admin page `/admin/quarantine`: list, filter, reason meanings, record detail and the replay command for operators; replay stays a CLI action (PRP-79, PR #473).
- Quickstart `docs/connectors/quickstart.md` ("connect your agent in ten minutes") and runbook `docs/runbooks/quarantine.md`; the local-stack tests run the quickstart code from the doc (PRP-79, PR #473).
