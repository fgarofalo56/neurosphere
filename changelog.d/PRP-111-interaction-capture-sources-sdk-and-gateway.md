### Added
- Three opt-in sources for interaction capture (PRP-111), all off by default and all needing an approved capture policy for the source and domain: the agent SDK, tool call arguments and results on OTLP spans, and the API Management gateway message log. Every source goes through the same capture path at the ingest edge.
- Two producer routes: `POST /api/v1/ingest/capture-scope` tells a producer whether content for one of its sources and a domain would be captured, and `POST /api/v1/ingest/interactions` takes one telemetry event with its content.
- Capture status rows `sdk`, `otlp_tool_parts` and `gateway_log`, with a per-source captured count and `dropped_reasons` counters for content dropped at the edge.
- `neurosphere_agent.capture` in the agent SDK: an explicit capture call, enabled with `NS_AGENT_CAPTURE_ENABLED` and `NS_AGENT_CAPTURE_DOMAIN_ID`, that removes credentials in the agent process before sending and sends nothing without a covering policy.
- A gateway message content query in the Azure Monitor connector and content capture in the gateway poller, switched on with `NS_GATEWAY_POLL_CAPTURE_ENABLED`, paced so telemetry keeps flowing. Not available in Azure Government.
- A live gate script, `scripts/gates/gateway_capture_live.py`, for the gateway source (not run yet).

### Changed
- Credential detectors replace a labelled credential value whole, whatever its length.
- A `payload_ref` supplied by a producer in telemetry is dropped on `/events` (and on the new content route) and counted; only the capture pipeline sets it.
- The OTLP edge reads the resource attribute `neurosphere.domain_id` and stamps the domain when it belongs to the producer's own cloud and customer, so OTLP spans can be captured.
- `NS_GATEWAY_POLL_CAPTURE_ENABLED` is honoured for gateway pollers configured on the admin connector page too.
- The agent SDK drops tool call arguments and results from exported spans and counts them.

### Security
- Labelled credentials longer than 512 characters were only partly redacted; the rest of the value could be stored. They are now replaced in full.
