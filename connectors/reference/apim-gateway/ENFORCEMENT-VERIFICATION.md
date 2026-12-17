# Gateway enforcement: what Microsoft Learn verifies (PRP-112 item 1)

Retrieved 2026-12-17 from Microsoft Learn by the PRP-112 orchestrator session; the implementing
session had no Learn access and works from those excerpts. Each row says what the source states,
whether it is verified, and what PRP-112 builds from it. Nothing below ran against a real gateway:
G17 manage, including the enforcement step, is OPEN and handed to PRP-136. Every claim the code
makes is "verified on the in-memory twin only" until that evidence exists.

## Capabilities

| # | Question | What Learn states (source, 2026-12-17) | Verified | Decision |
|---|----------|-----------------------------------------|----------|----------|
| 1 | How a request names its deployment on the Azure OpenAI route | `POST {endpoint}/openai/deployments/{deployment-id}/chat/completions?api-version=...`; `deployment-id` is a path parameter ([chat completions](https://learn.microsoft.com/azure/foundry/openai/reference#chat-completions)) | yes | Build: the fragment reads `deployment-id` from the matched path parameters |
| 2 | How a request names its deployment on the v1 route | `POST {endpoint}/openai/v1/chat/completions` has no deployment in the path; the required body field `model` is "the model deployment identifier" ([create chat completion](https://learn.microsoft.com/azure/ai-foundry/openai/reference-preview-latest#create-chat-completion)) | yes | Build: when no `deployment-id` path parameter matched, the fragment reads body `model` |
| 3 | Does a request name the model (name and version) at all | Neither route carries the model name or version; both name a deployment (rows 1 and 2) | yes (absence) | Not built: `allowed_models` entries stay audit-only (detected by the PRP-105 evaluator over gateway telemetry); only `allowed_deployment_ids` compile to the gateway |
| 4 | Reading path parameters in a policy expression | `context.Request.MatchedParameters` is `IReadOnlyDictionary<string,string>` of the operation's URL template parameters ([policy expressions, context variable](https://learn.microsoft.com/azure/api-management/api-management-policy-expressions#context-variable)) | yes | Build (row 1) |
| 5 | Reading the request body in a policy expression | `context.Request.Body` is `IMessageBody` or null; `Body.As<T>(bool preserveContent = false)` with T in string, byte[], JObject, JToken, JArray and XML types; by default it reads the original stream and makes the body unavailable afterwards, `preserveContent: true` operates on a copy ([policy expressions, context variable](https://learn.microsoft.com/azure/api-management/api-management-policy-expressions#context-variable)). Fragments that read the body must use `preserveContent: true` so it stays available to later fragments and the backend ([fragment policy coordination, best practices](https://learn.microsoft.com/azure/api-management/fragment-policy-coordination#best-practices)) | yes | Build: `Body.As<JObject>(preserveContent: true)`, null-checked |
| 6 | Does reading the body break streaming | Learn says nothing specific about reading a streaming request's body; `stream: true` affects the response, not the request body | request-body read with `preserveContent` verified; effect on streamed responses not documented, unverified | Build the read with `preserveContent: true`; the runbook lists the streamed-response effect as unverified (G17 enforcement step) |
| 7 | Errors in expressions | An exception in a policy expression is a runtime error at the gateway ([policy expressions](https://learn.microsoft.com/azure/api-management/api-management-policy-expressions)) | yes | Build defensively: a missing path parameter, a null body, a missing or non-string `model` all fall through to the 403. A body that is not JSON at all makes `Body.As<JObject>` throw, which is a gateway policy error (the call fails closed, but as an error, not the 403). How that error surfaces on a real gateway is open until PRP-136 |
| 8 | `choose` | At least one `<when condition=...>`, optional `<otherwise/>`, first true `when` wins; sections inbound, outbound, backend, on-error; scopes global, workspace, product, API, operation; all gateways ([choose](https://learn.microsoft.com/azure/api-management/choose-policy)) | yes | Build: one `when` in inbound, product scope (fragment included by the grant product policy) |
| 9 | `return-response` | Cancels pipeline execution and returns a default (200, no body) or custom response; children `set-status`, `set-header`, `set-body`; sections inbound, outbound, backend, on-error; all scopes incl. product; all gateways incl. consumption and self-hosted. A liquid template inside its `set-body` gets an empty input ([return-response](https://learn.microsoft.com/azure/api-management/return-response-policy)) | yes | Build: 403 with a fixed JSON body (no liquid, no expression) |
| 10 | Content safety at the gateway | `llm-content-safety` exists on Developer, Basic, Basic v2, Standard, Standard v2, Premium and Premium v2; inbound or outbound; scopes global, workspace, product, API. Prerequisites: an Azure AI Content Safety resource and an APIM backend to `https://<name>.cognitiveservices.azure.com` with the APIM managed identity holding Cognitive Services User and resource id `https://cognitiveservices.azure.com`. It returns 403 on detection; for streamed responses it stops forwarding events and returns no 403. Backend-id references skip linked-access checks ([llm-content-safety](https://learn.microsoft.com/azure/api-management/llm-content-safety-policy)) | yes (existence and prerequisites) | Not built: PRP-99 has no content-safety rule kind (clarification 1). Recorded for a future rule kind |
| 11 | Per-consumer token limits | `llm-token-limit` is not available on the Consumption tier; it works on OpenAI Chat Completions/Responses, Anthropic Messages (v2 tiers) and Vertex schemas ([llm-token-limit](https://learn.microsoft.com/azure/api-management/llm-token-limit-policy), [AI gateway policies](https://learn.microsoft.com/azure/api-management/api-management-policies#ai-gateway)) | yes | Not this PRP: limits stay `budget_cap_change` on the grant fragment (PRP-34, PRP-115). Context only |
| 12 | Azure Government | Learn states only that the Consumption tier is not offered in US Government ([features by tier](https://learn.microsoft.com/azure/api-management/api-management-features)). No Learn statement was found on AI-gateway policy availability in Azure Government | unverified | Not built: Government stays advisory (clarification 8, `connector.government_refusal`); the bindings page says "Government: audit only, the gateway cannot be managed in this cloud" |

## What PRP-112 codes from this

- One fragment, `policies/templates/gov-model-allow.xml`, included in the product policy of
  NeuroSphere-owned `ns-grant-*` products only. It takes the deployment from the
  `deployment-id` path parameter (row 1), else from body `model` read with
  `preserveContent: true` (rows 2 and 5), and answers 403 through `return-response` when the
  deployment is not on the allowed list (rows 8 and 9). A request that names no deployment is
  refused the same way.
- The allowed list holds deployment names only, each matched against
  `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` before it is rendered, so no caller or model text reaches
  the C# expression or the XML. Model name and version entries stay audit-only (row 3).
- The deployment-id template parameter name is taken from the Azure OpenAI REST reference. An API
  imported with another parameter name falls through to the body read and, without a body
  `model`, is refused 403: fail closed, recorded in the runbook.

## Open until PRP-136

- Whether the fragment behaves as documented on a real gateway (G17 manage enforcement step).
- The effect of the body read on streamed responses (row 6).
- AI-gateway policy availability in Azure Government (row 12).
