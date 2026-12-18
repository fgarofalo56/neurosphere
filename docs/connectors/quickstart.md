# Connect your agent in ten minutes

This page takes an agent from nothing to a `draft` entry in the NeuroSphere catalog and a node on the live map, using the `neurosphere-agent` Python package. The package sends OTLP/JSON spans to the ingest edge with a bearer token. Spans and events never carry prompt or response bodies, or tool call arguments and results: those fields are dropped before send and counted. Sending that content takes a separate, explicit call that is off by default; see [Opt-in interaction capture](#7-opt-in-interaction-capture).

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

## 7. Opt-in interaction capture

Capture is off by default. Content leaves your process only when both of these are true:

1. Your application opts in, in code or with `NS_AGENT_CAPTURE_ENABLED=true`.
2. The server has an approved capture policy that covers your source and domain. The SDK asks the edge first, and sends no content when the answer is no or when the edge cannot be reached.

While your application has not opted in, the capture call makes no network request at all.

To opt in from the environment:

```bash
export NS_AGENT_CAPTURE_ENABLED=true
export NS_AGENT_CAPTURE_DOMAIN_ID=commercial:synthco:sandbox:domain:dom-001
```

| Variable | Default | Meaning |
|----------|---------|---------|
| `NS_AGENT_CAPTURE_ENABLED` | `false` | Only the word `true` (any case) opts in. Any other value leaves capture off. |
| `NS_AGENT_CAPTURE_DOMAIN_ID` | not set | The id of the domain your agent belongs to. Capture needs it, here or in code. |

Options set in code win over the environment. Call `init` first, as in step 3. In this example, `DOMAIN_ID`, `question` and `call_model` are yours:

```python
from neurosphere_agent.capture import CaptureOptions, capture_interaction, configure

configure(CaptureOptions(enabled=True, parts=("prompt", "response"), domain_id=DOMAIN_ID))
with ns.agent_span(model="gpt-4o", provider="azure.ai.openai") as span:
    answer = call_model(question)
    ids = span.get_span_context()
event_id = f"{ids.trace_id:032x}:{ids.span_id:016x}"
outcome = capture_interaction(event_id, prompt=question, response=answer)
print("capture:", outcome.captured, outcome.reason)
```

If your producer credential covers more than one source, also set `source_id` in `CaptureOptions`.

### What is sent

- Only the parts that you pass, that your options allow and that the policy allows. The parts are `prompt`, `response`, `tool_input`, `tool_output` and `system_instructions`, each as text.
- One small event that links the content to the original span by trace id. It has its own id (your event id plus `:interaction`) and no token counts, so it does not count as extra usage.

Before anything is sent, the SDK looks for credentials (private keys, tokens, API keys, connection strings, and passwords in URLs or assignments) and replaces each one with a placeholder such as `[[ns-redacted:jwt]]`. A long random-looking string that could be a key is replaced too, as `[[ns-redacted:other]]`. If that check fails, the content is dropped. It covers known credential formats and patterns, so do not rely on it to find every secret. It does not remove personal data: the server does that when it applies the full redaction policy, before anything is stored.

Text longer than the policy allows is cut after redaction. The SDK sends up to 512 characters more than the policy limit, and the edge removes them before it stores the content. `outcome.truncated_parts` names the parts that were cut.

### What a call does to your agent

`capture_interaction` does not raise for a failure. It returns a reason code and counts, never the content. The call waits for the edge to answer, so keep it out of latency-sensitive code. Content is sent at most once: the SDK tries again only when the edge answers 429 (rate limited), and any other failure drops the content.

The policy answer is cached for the time the server sets, so a policy change can take that long to reach your agent. The edge checks the policy again on every post.

`capture_counters()`, from the same module, returns the totals for the process:

| Counter | Meaning |
|---------|---------|
| `capture.sent` | Calls the edge confirmed as captured. |
| `capture.skipped_no_policy` | Calls skipped because no policy allows this source and domain, or because no allowed part was left to send. |
| `capture.redacted_credentials` | Credentials replaced before sending. |
| `capture.failed` | Calls that failed: for example no domain set, the edge unreachable, redaction failed, or the edge did not keep the content. |

## 8. Policy guard (cooperative)

The guard lets your agent ask NeuroSphere, before it acts, whether a model call, a tool use or a data access matches a published policy. It answers `allow`, `deny` or `audit` with the ids of the matching rules.

The guard is cooperative, not a security boundary; enforcement happens only at the gateway (PRP-112) and on NeuroSphere's own tool paths (PRP-113). The answer is advice that your code chooses to follow. An agent that does not ask is not constrained by the guard.

It uses the same deployment URL and producer credential as step 3, and asks about the agent that `NS_AGENT_ID` names. That agent must be in the catalog under one of your producer's sources. In this example, `call_model`, `pick_other_model` and `question` are yours:

```python
from neurosphere_agent import guard

decision = guard.check_model("gpt-4o")
if decision.effect == "deny":
    answer = pick_other_model(question)
else:
    answer = call_model("gpt-4o", question)

guard.require_allowed(guard.check_tool(TOOL_ID))  # raises GuardDenied on deny
```

`check_tool(tool_id)` asks about a tool use, `check_tool(mcp_server_id=...)` about an MCP server call, and `check_data_access(asset_ids, access="read")` about up to 20 catalog data assets. Each returns a `GuardDecision` with `effect`, `matches` (policy id, version, rule id, rule kind and effect, never rule settings), `reasons`, `degraded`, `fail_open` and `advisory`, which is always `True`.

What the answers mean:

| Effect | Meaning |
|--------|---------|
| `allow` | No published policy matches at the `sdk` point. |
| `audit` | A policy matches, but it is in audit mode. NeuroSphere records it; your agent may go ahead. |
| `deny` | A policy matches whose `sdk` binding an approved change has moved out of audit mode. |

### When the guard cannot ask

A timeout (300 ms by default), a network error, a 5xx, a 429 or a 503 means the guard answers from its failure mode:

| Variable | Default | Meaning |
|----------|---------|---------|
| `NS_AGENT_GUARD_FAILURE_MODE` | not set | `fail_open` answers `allow` with `fail_open=True`. `fail_closed` answers `deny` with reason `guard_unavailable`. When neither the code nor this variable sets it, the server's choice applies, and without one the guard fails open. |

You can also set it in code, which wins over the environment:

```python
guard.configure_guard(guard.GuardOptions(failure_mode="fail_closed", timeout_ms=500))
```

The guard logs one warning per outage, not one per call. On its next successful call it tells the server how many answers failed open, and that count shows on the status page for your producer. If the guard never reaches the server again, the server cannot see the outage: watch `guard_stats()["fail_open"]` in your own monitoring.

Answers are cached for the time the server sets (60 seconds by default), so a policy change can take that long to reach your agent. The guard keeps at most 1024 answers; set `cache_size` in `GuardOptions` to change that. Apart from `require_allowed`, the guard does not raise.
