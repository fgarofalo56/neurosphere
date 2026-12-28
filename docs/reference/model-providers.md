# Model providers, telemetry export and portable analytics

Operator settings and the provider request shapes for deployments that are not on Azure
(`NS_PLATFORM` of `aws`, `gcp` or `kubernetes`). Nothing on this page has been run against a
real provider: every adapter is tested with recorded exchanges and local containers only.

## What works today

| Feature | State |
|---|---|
| Copilot with `openai_compatible`, `bedrock` or `vertex` | Built. Disabled with `not_verified`: the shipped capability matrix has no row for these models, so none can be enabled yet. |
| Judge with `openai_compatible` or `bedrock` | Built. Not wired into the evaluation worker. |
| Judge with `vertex` | Not built (`judge_not_verified`). |
| Outbound credentials off Azure | Bedrock signs with the EKS role, Vertex uses the GKE service account, and `openai_compatible` sends the token `NS_SECRETS_MODEL_TOKEN_REFERENCE` names. See `docs/runbooks/workload-identity.md`. |
| OTLP export | Built. |
| PostgreSQL analytics | Built. The matrix enables it on `aws` and `gcp` only; the connection pool is not wired (`analytics_executor_unavailable`). |

## Settings

| Variable | Meaning |
|---|---|
| `NS_COPILOT_MODE` | `openai_compatible`, `bedrock` or `vertex`, in addition to the Azure modes. |
| `NS_COPILOT_ENDPOINT` | The provider base URL, https only. For `bedrock`, the Bedrock runtime URL of the region or of a VPC endpoint. |
| `NS_COPILOT_DEPLOYMENT` | The provider's model id. |
| `NS_COPILOT_REGION` | The region the matrix is checked for, and the signing region for `bedrock`. |
| `NS_COPILOT_MODEL_FEATURE` | The matrix feature of the model. |
| `NS_COPILOT_APPROVED_HOSTS` | Comma-separated hostnames. The endpoint host must equal one of them; there is no suffix or substring match. Ignored on Azure. |
| `NS_TELEMETRY_EXPORTER` | `azure_monitor` (default), `otlp` or `none`. Any other value stops startup. Nothing is exported when `NS_ENV=local`. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Base URL of the Collector; `/v1/traces` and `/v1/metrics` are appended. No credentials, query or fragment. |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` | Full URL for one signal, used as given. |
| `OTEL_EXPORTER_OTLP_HEADERS` | Read by the OpenTelemetry SDK. Set it from the platform's secret store, never in a file. |
| `NS_ANALYTICS_BACKEND` | `postgres`, in addition to the existing backends. |
| `NS_ANALYTICS_REGION` | The region the matrix is checked for. |

Sending a credential in `OTEL_EXPORTER_OTLP_HEADERS` over plain `http` is for in-cluster
Collectors only. Use `https` for anything that leaves the cluster.

Government deployments run on Azure only. The three portable kinds are refused there with
`endpoint_cloud_mismatch`, and Government host rules are unchanged.

## OpenAI-compatible chat completions

Request: `POST <endpoint>/chat/completions` with `Authorization: Bearer <token>` and a body of
`model`, `messages`, `stream: true`, `stream_options.include_usage`, `max_completion_tokens` and
`tools`. The judge sends `stream: false`, `temperature: 0` and
`response_format: {"type": "json_object"}`.

Sources, read 2026-12-28:

* request fields, `finish_reason` values and usage fields:
  [chat completions reference](https://developers.openai.com/api/reference/resources/chat)
* streamed `tool_calls` delta (`index`, `id`, `function.name`, `function.arguments`):
  [streaming events](https://developers.openai.com/api/reference/resources/chat/subresources/completions/streaming-events)

UNVERIFIED: how far any particular compatible server follows these (for example whether it
accepts `max_completion_tokens` or reports usage in the stream). A server that omits usage
leaves it unknown; an unknown finish reason is refused.

## Amazon Bedrock

The adapter calls `ConverseStream` and the judge calls `Converse`, signed with SigV4.

* Request: `modelId`, `messages` (content blocks `text`, `toolUse`, `toolResult`), `system`,
  `inferenceConfig.maxTokens`, `toolConfig.tools[].toolSpec` with `inputSchema.json`.
* Stream events: `messageStart`, `contentBlockStart` (`start.toolUse`), `contentBlockDelta`
  (`delta.text` or `delta.toolUse.input`), `contentBlockStop`, `messageStop` (`stopReason`),
  `metadata` (`usage.inputTokens`, `usage.outputTokens`).
* `stopReason`: `end_turn`, `tool_use`, `max_tokens`, `stop_sequence`, `guardrail_intervened`,
  `content_filtered`, `malformed_model_output`, `malformed_tool_use`,
  `model_context_window_exceeded`. The two `malformed_` values are refused.
* Errors: `ValidationException` 400, `AccessDeniedException` 403, `ResourceNotFoundException`
  404, `ModelTimeoutException` 408, `ModelErrorException` 424, `ModelNotReadyException` and
  `ThrottlingException` 429, `InternalServerException` 500, `ServiceUnavailableException` 503,
  and `ModelStreamErrorException` 424 inside a stream. 408 and 424 are reported as a transient
  dependency failure.

Sources, read 2026-12-28:
[ConverseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html),
[Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html).
Nested member names come from the `bedrock-runtime` service model shipped in the locked
botocore, and the tests validate the requests and recorded events against it.

Test replay: a fake client returns the event dictionaries boto3 documents. The binary event
stream framing is not exercised (UNVERIFIED until a live run).

Credentials: the client holds only the credentials object the platform supplies. It reads no AWS
profile or config file, ignores `AWS_ENDPOINT_URL*` and `AWS_BEARER_TOKEN_BEDROCK`, and makes
one attempt per call.

## Vertex AI

Decision: use the OpenAI-compatible endpoint. It takes streaming, tools and a bearer token, so
`vertex` is a configuration of the `openai_compatible` adapter with its own kind.

Verified, read 2026-12-28:

* base URL `https://aiplatform.googleapis.com/v1/projects/<project>/locations/<location>/endpoints/openapi`,
  model id `google/<model>`, scope `https://www.googleapis.com/auth/cloud-platform`, streaming and
  tool calling:
  [OpenAI compatibility](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/start/openai)
* roles including `tool`, `max_completion_tokens` as an alias of `max_tokens`, function tools,
  and that unsupported parameters are ignored:
  [supported parameters](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/migrate/openai/overview)
* regional hostnames `<location>-aiplatform.googleapis.com`:
  [locations](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/learn/locations)

UNVERIFIED:

* `finish_reason` values. The OpenAI values are accepted; anything else is refused.
* usage in the stream. `stream_options` is not on the parameter list; usage stays unknown if
  none is sent.
* `response_format` `json_object`. The Vertex judge is therefore not built.
* whether streamed tool calls carry `index`. Two call ids on one index are refused.
* how the tool parameter schema is read. Google describes it as OpenAPI, not JSON Schema.

## Collector configurations

`infra/observability/collector/{aws,gcp,onprem}.yaml`, image
`otel/opentelemetry-collector-contrib:0.165.0`. Verified 2026-12-28:

* [contrib 0.165.0 build manifest](https://raw.githubusercontent.com/open-telemetry/opentelemetry-collector-releases/v0.165.0/distributions/otelcol-contrib/manifest.yaml)
  includes `awsxray`, `awsemf`, `googlecloud` and `otlp_http`
* [awsxray](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/exporter/awsxrayexporter) (traces),
  [awsemf](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/exporter/awsemfexporter) (metrics),
  [googlecloud](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/exporter/googlecloudexporter) (traces and metrics)
* [otlp_http at 0.165.0](https://raw.githubusercontent.com/open-telemetry/opentelemetry-collector/v0.165.0/exporter/otlphttpexporter/README.md);
  `otlphttp` is a deprecated alias
* [OTLP exporter variables](https://opentelemetry.io/docs/languages/sdk-configuration/otlp-exporter/)

The configurations are parsed by a test. No Collector has been started with them (UNVERIFIED).

## PostgreSQL analytics

Fixed, parameterised statements over `<schema>.ns_analytics_events` (default schema
`analytics`), in a read-only transaction with a 30 second `statement_timeout`. A quantile is
`percentile_cont`. PostgreSQL reports no rows scanned here, so the row budget counts the rows
that passed the filters and is checked after the statement; cost units are 0.

## Live checks still open

One real turn each on Bedrock, Vertex and an OpenAI-compatible endpoint; an OTLP export into a
real Collector backend; PostgreSQL analytics on Amazon RDS or Cloud SQL; Databricks on AWS or
GCP with a neutral token provider (the Databricks configuration still accepts Azure workspace
hosts only). All need `NS_LIVE_APPROVED=1` and an operator.
