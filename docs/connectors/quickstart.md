# Connect your agent in ten minutes

This page takes an agent from nothing to a `draft` entry in the NeuroSphere catalog and a node on the live map, using the `neurosphere-agent` Python package. The package sends OTLP/JSON spans to the ingest edge with a bearer token. It never sends prompt or response bodies: they are dropped before send and counted, and there is no option to turn that off.

## 1. Get a producer credential

The edge authenticates a producer with `Authorization: Bearer <producer id>.<secret>`. The SDK reads that value from the environment variable `NS_AGENT_INGEST_TOKEN`.

- Hosted or shared environments: an administrator registers a producer in the admin console (page `/admin/sources/producers`) or with `POST /api/v1/admin/sources/producers`. The 201 response carries the secret once; store it in your secret manager and hand it to the agent as `NS_AGENT_INGEST_TOKEN`. See [the ingest runbook](../runbooks/ingest.md) for the full producer lifecycle (rotate, disable).
- Local stack (dev only): the compose stack registers a throwaway producer `dev-ingest` (customer `synthco`, source `dev-source`). Its secret is documented in the "Local compose" section of [the ingest runbook](../runbooks/ingest.md). It protects an emulator-only stack and must never be registered in a hosted environment.

Set the environment before you run anything:

```bash
export NS_AGENT_INGEST_URL=http://127.0.0.1:8000
export NS_AGENT_INGEST_TOKEN=<producer id>.<secret>
```

`NS_AGENT_INGEST_URL` is the edge root. Cleartext `http` is accepted only for loopback; everything else must be `https`.

## 2. Install

From a checkout of this repository, `uv sync` installs the package with the rest of the workspace. To install it on its own:

```bash
uv pip install -e connectors/agent-sdk-python
```

## 3. Send one span

The snippet below is the one the integration test runs verbatim. It reads the URL and the token from the environment and takes the agent id from a variable you can override.

<!-- quickstart:begin -->
```python
import os
import neurosphere_agent as ns

AGENT_ID = os.environ.get("NS_AGENT_ID", "quickstart-agent")
ns.init(agent_id=AGENT_ID)  # NS_AGENT_INGEST_URL and NS_AGENT_INGEST_TOKEN come from the environment
check = ns.verify_connection()
print("connection:", check.ok, check.reason, check.next_step)
with ns.agent_span(model="gpt-4o", provider="azure.ai.openai", input_tokens=120, output_tokens=40):
    pass  # your agent step runs here
ns.flush()
ns.shutdown()
if not check.ok:
    raise SystemExit(1)
```
<!-- quickstart:end -->

`init` sets up a background exporter; `agent_span` marks one step; `flush` and `shutdown` send what is pending before the process exits.

## 4. Read the connection check

`verify_connection()` posts one empty but valid OTLP/JSON document, which ingests no data, and returns `ok`, a `reason` code and a plain-English `next_step`. It never includes the credential or a response body.

| Reason | Meaning | What to do |
|--------|---------|------------|
| `ok` | The edge accepted the request. | Nothing. |
| `sdk_not_configured` | `init` was not called or the URL or token is missing. | Set `NS_AGENT_INGEST_URL` and `NS_AGENT_INGEST_TOKEN`. |
| `ingest_not_configured` | The edge answers 503: ingest has no producers configured. | Ask the operator to configure ingest producers. |
| `unauthorized` | The edge answers 401. | Check the token is the producer credential for this agent and was not rotated or disabled. |
| `rate_limited` | The edge answers 429. | Wait and retry, or ask the operator to raise the limit. |
| `unreachable` | No answer from the URL. | Check the URL, DNS, proxy and firewall. |
| `unsupported_media_type` | The edge refused the format. | Check the URL points at the NeuroSphere edge and the SDK version matches it. |
| `rejected` | The edge refused the request for another 4xx reason. | Check the SDK version matches the edge version. |
| `server_error` | The edge answers 5xx. | Retry shortly; if it persists, ask the operator to check the API logs. |

## 5. See the agent

An agent the catalog has not seen becomes a `draft` entity with `discovered_from=telemetry` once the worker has processed the span (within the projection interval, usually seconds locally).

A draft needs a domain. The quickstart span carries none, so the worker stamps the domain named by the worker setting `NS_AGENT_IDENTITY_DISCOVERY_DOMAIN` (a domain id of the same cloud and customer). The local compose stack sets it to the seeded sandbox domain `commercial:synthco:sandbox:domain:dom-001`. In a hosted environment an administrator sets it; while it is unset the edge still accepts your spans, but no draft is created and the worker counts `agent_undiscoverable_no_domain` (see `docs/runbooks/agent-identity-resolution.md`).

- Catalog: open the Catalog page and filter by lifecycle `draft`, or call `GET /api/v1/catalog/entities?entity_type=agent&lifecycle=draft`.
- Map: open the live map for the agent's domain; the draft agent appears as a node.

A draft is not approved. A steward reviews it through the catalog review queue before it counts as governed.

## 6. Find a rejected event

An event the worker cannot accept is quarantined with a reason code, never dropped silently. A customer-level administrator can see them:

- Admin console: the Quarantine page, route `/admin/quarantine`.
- API: `GET /api/v1/admin/quarantine` returns `{items, next_cursor, truncated}`; each item has `doc_id`, `reason`, `attempts`, `quarantined_at`, `source_id`, `event_id` and `replayed`. `GET /api/v1/admin/quarantine/{doc_id}` returns one record.

Replay is an operator action done with the replay CLI. See [the quarantine runbook](../runbooks/quarantine.md).
