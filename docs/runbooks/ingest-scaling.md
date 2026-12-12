# Runbook: ingest throughput and scaling

This runbook is for the SRE or operator who needs to know how the ingest edge and the ingestion workers scale, which knobs move the numbers, and how to run the end-to-end latency profiles. Producer registration and the edge itself are in [the ingest runbook](ingest.md); rejected events are in [the quarantine runbook](quarantine.md).

**Status: the real-Azure 1k and 10k events per second runs, the capture-on run, KEDA behaviour on a real cluster and an Event Hubs partition change were NOT run. They are OPEN and handed to PRP-66.** The only numbers that exist were measured on the local compose stack against emulators on a shared host. They are emulator results, not product capacity, and no target below is a promise. G07 stays OPEN until a real-Azure run is recorded.

## Knobs

Every knob defaults to today's behaviour: set nothing and nothing changes.

| Knob | Where | Default | Effect |
|---|---|---|---|
| `WEB_CONCURRENCY` | API container environment (uvicorn reads it as the default of `--workers`, uvicorn 0.54) | unset, one process | N edge processes per API pod or container. No Dockerfile change. Helm: `--set env.WEB_CONCURRENCY=N`. |
| `NS_INGEST_MAX_IN_FLIGHT` | API environment | unset, unlimited | Per-process cap on ingest requests being served. Beyond it the edge answers 429 with reason `ingest_overloaded` and a `Retry-After` header at once, publishes nothing for the request and counts `ingest_overloaded_total`. Never queues. |
| `NS_INGEST_PUBLISH_CONCURRENCY` | API environment | 1, sequential | Partition-key groups sent to Event Hubs concurrently inside one publish call. Per-key order is kept. |
| Partition count | Event Hubs, `eventHubs.partitions` in the Helm values, `partitionCount` in the demo Bicep | 4 | Upper bound on useful ingestion consumers (see the partitions bound below). |
| `workers.pools` | Helm values | empty, one workers Deployment | One Deployment per pool, each with its own roles and replicas. |
| `autoscaling.enabled` and `autoscaling.*` | Helm values | false | HPA for the API (CPU), KEDA ScaledObject for the ingestion pool (Event Hubs lag). |
| KEDA `lagThreshold` | `autoscaling.workers.ingestion.lagThreshold` | 64 unprocessed events per replica | Becomes `unprocessedEventThreshold` on the scaler. Lower scales out sooner. |
| `podDisruptionBudget.enabled` | Helm values | false | PodDisruptionBudgets for the API and every worker pool, `maxUnavailable` 1. |

Related per-producer limits: `NS_INGEST_RATE_LIMIT_RPS` (default 20) and `NS_INGEST_RATE_LIMIT_BURST` (default 40).

## Per-process state and effective limits

Several pieces of edge state live inside one process. With N processes per replica and R replicas, the limits multiply.

| State | Per process | Effective limit |
|---|---|---|
| Per-producer token bucket (ingest limits module) | 20 requests per second, burst 40 | rate times N times R per producer, for example 20 x 4 x 3 = 240 requests per second per producer and a burst of 480 |
| In-flight cap | `NS_INGEST_MAX_IN_FLIGHT` | cap times N times R |
| Publish concurrency | a semaphore per publish call | `NS_INGEST_PUBLISH_CONCURRENCY` times in-flight requests times N times R. It is not a global bound. |
| Producer snapshot (producer store refresher) | one copy, refreshed every 30 seconds | N times R copies and N times R store reads per interval. A change reaches every process within one refresh interval. |
| Realtime delta cache and pump | one per process; a WebSocket pins to one process | the Cosmos poll load is N times R |
| Startup hooks (stored settings, container bootstrap) | run once per process | N times R runs. They are idempotent. |

A shared cross-process rate limiter was deliberately not built: it adds a store hop to the hottest path. If measurement ever shows abuse, revisit it.

Never run more than one process with in-memory backends (`NS_ENV=local` without Cosmos): each process would hold its own documents. The compose stack uses the Cosmos emulator, so stores are shared there.

## CPU sizing

`api.resources.limits.cpu` is `"1"` and the request is `250m`. Each extra uvicorn process wants about one more core, so `WEB_CONCURRENCY=4` under a limit of 1 CPU is throttled and gains little. Raise the request and the limit together with the process count. The API HPA scales on utilization of the CPU request, so a small request makes it scale out early. The chart defaults are left unchanged on purpose so installs that do not use autoscaling render exactly as before.

## Partitions bound

Consumers in one consumer group cannot outnumber the partitions of the hub; a replica beyond the partition count sits idle. The chart therefore renders the KEDA `maxReplicaCount` as the smaller of `autoscaling.workers.ingestion.maxReplicas` and `eventHubs.partitions`, and fails if `minReplicas` exceeds that. Keep `eventHubs.partitions` equal to the real hub.

- A non-autoscaled ingestion pool with `replicas` above 1 is NOT capped by the chart. Keep it at or below the partition count yourself.
- Raising the partition count means recreating the hub (or, on a tier that allows it, an operator-run change) and then updating `eventHubs.partitions` and the Bicep `partitionCount`. It is operator-gated and was not exercised here. Existing consumer checkpoints are per partition; plan a drain first.

## Worker pools and the role safety list

Only the `ingestion` role may run at more than one replica. Its consumer is an Event Hubs processor with partition load balancing and a blob checkpoint store. Every other role is single-instance and the chart fails the render if one is placed in a scaled pool:

- `projections` and `aggregates` are single-writer per customer (one outbox checkpoint per sink and customer). They are not scalable without leased per-customer ownership; that is tracked in issue 494. An earlier plan listed them as scalable; the code does not support that.
- `actions`, `hitl_timers`, `lifecycle`, `evaluation`, `recommendations` and the periodic pollers (`gateway_poll`, `foundry_discovery`, `billing_export`, `azure_monitor_ai`, `detections`, `policy_eval`, `notifications`) run timers or watermark pollers where a second replica repeats work or races.

When `workers.pools` is set, the single `<release>-workers` Deployment is NOT rendered. Each pool becomes `<release>-workers-<pool name>` and the Service keeps the name `<release>-workers`, selecting every pool through the shared component label. A script or alert that looks for the old Deployment name needs the pool name instead. The CI fixture `infra/helm/ci/values-autoscale.yaml` shows one scalable `ingest` pool and one `singletons` pool at one replica.

## KEDA prerequisite

The chart does not install KEDA. The operator installs KEDA 2.x with the `azure-eventhub` scaler first. The ScaledObject uses workload identity: a TriggerAuthentication with pod identity provider `azure-workload`. The identity named by `serviceAccount.workloadIdentity.clientId` is passed as the `identityId`, and it needs two role assignments, both operator-owned:

- `Azure Event Hubs Data Receiver` on the Event Hubs namespace
- `Storage Blob Data Reader` on the storage account holding the checkpoint container

Confirm in the live gate that the `identityId` the chart renders (the workload identity client id) is the identity that actually holds these two roles and that KEDA can use it; this was not verified on a real cluster. The scaler's checkpoint settings (`eventHubName`, `consumerGroup`, `checkpointContainer`, namespace and storage account) must match `NS_INGESTION_EVENTHUB_NAME`, `NS_INGESTION_CONSUMER_GROUP`, `NS_INGESTION_CHECKPOINT_CONTAINER`, `NS_INGESTION_EVENTHUBS_NAMESPACE` and `NS_INGESTION_STORAGE_ACCOUNT` on the workers, or the scaler reads a different checkpoint than the workers write. After enabling, check with `kubectl get scaledobject` that the object is Ready and Active when there is lag.

## Local run (compose, emulators)

The override sets `WEB_CONCURRENCY` on the `api` service only; the root compose file is not edited. The default is 2 processes; `NS_API_WEB_CONCURRENCY` changes it. Run from the repository root.

```bash
docker compose -f docker-compose.yml -f tests/load/ingest_e2e/compose.multiworker.yml --profile app up -d --wait
NS_API_WEB_CONCURRENCY=4 docker compose -f docker-compose.yml -f tests/load/ingest_e2e/compose.multiworker.yml --profile app up -d --wait
uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py pilot-1k --dry-run --host http://127.0.0.1:8000
uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py pilot-1k --host http://127.0.0.1:8000 --out docs/evidence/G07/ingest
```

`--dry-run` prints the plan and makes no network call. The run needs `NS_LOAD_CREDENTIALS_JSON`, `NS_E2E_PROBE_PRODUCER_ID`, `NS_E2E_PROBE_PRODUCER_SECRET` and `NS_E2E_READER_TOKEN` in the environment (never on the command line); the `websockets` package is not a repository dependency, hence `uv run --with websockets`. Use `127.0.0.1`, not `localhost`: the emulators misbehave over IPv6. Read the local results as emulator and shared-host limits, not capacity.

### Local sequence: reader token, probe producer, baseline-matched run

Compose registers one producer and the load uses it. The latency probe must NOT reuse the load producer: it would be rate limited by the load it is measuring. Give the probe its own producer first. Work in a scratch directory under `temp/` (gitignored); every file below holds a credential, so none of it is committed.

1. Get a reader token with `data.read` and keep it in a file. The scope is the API application's default scope; the tenant and client id are yours.
2. Get a second token for an account with `config.manage` and export it as `NS_E2E_ADMIN_TOKEN` (placeholder below).
3. Provision the probe producer. It writes `NS_E2E_PROBE_PRODUCER_ID` and `NS_E2E_PROBE_PRODUCER_SECRET` to the env file; the secret is never printed. The env file must be under `temp/` and must not exist yet. A host other than loopback is refused unless `NS_LIVE_APPROVED=1`.
4. Load the env file and the reader token into your shell (as `NS_E2E_READER_TOKEN`), then run the baseline-matched profile.

```bash
az account get-access-token --tenant <tenant> --scope api://<api-client-id>/.default --query accessToken -o tsv > temp/<dir>/reader.token
export NS_E2E_ADMIN_TOKEN="<admin-token-with-config-manage>"
uv run python tests/load/ingest_e2e/provision_probe_producer.py --host http://127.0.0.1:8000 --env-file temp/<dir>/probe.env
uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py pilot-1k --host http://127.0.0.1:8000 --out docs/evidence/G07/ingest --users 20 --spawn-rate 20 --no-ramp --out-suffix baseline-matched
```

The runner flags: `--users` sets the locust users at full rate, `--spawn-rate` sets users started per second (ramp stages scale with it), `--no-ramp` runs one full stage instead of the profile's ramp, and `--out-suffix` appends a label to the evidence name. Users 20, spawn rate 20 and no ramp match how the 2026-11-15 baseline ran, so the numbers are comparable. Without `--spawn-rate` all of a stage's users start at once.

Evidence is written as `ingest-e2e-<date>-<profile>-<label>.json` (the label is the environment label slug, then the suffix when given). The locust artifacts for that run go under `<out>/locust/<evidence stem>/` and are listed in the evidence. The probe producer is registered for one source (`--probe-source`); the producer API has no per-domain field.

## Render the Helm autoscaling locally

```bash
helm template neurosphere infra/helm -f infra/helm/ci/values-ci.yaml -f infra/helm/ci/values-autoscale.yaml
helm template neurosphere infra/helm -f infra/helm/ci/values-ci.yaml --set env.WEB_CONCURRENCY=2
```

The first emits the HPA, the KEDA objects and the PodDisruptionBudgets from the CI fixture (placeholder names only). Replace its placeholder namespace and storage account names with your own in your values file.

## Before the real-Azure runs

None of this has happened yet. All of it must be in place first:

1. A named, sized environment on real Event Hubs and Cosmos: the Helm cluster with KEDA and the pools above, or the App Service deployment. Record the environment label you will pass as `--environment-label`.
2. Operator approval: `NS_LIVE_APPROVED=1` set on the run command, and a spend row with a cap in USD in the evidence README before the first billable step.
3. The VPN where the data plane is private. Hosted Cosmos is private, so the load host must reach the edge, the catalog route and the map WebSocket through the point-to-site VPN or from inside the network. See the hosted demo runbook in [the deploy section](../deploy/hosted-demo.md).
4. A dedicated probe producer registered for the load domain (so probes never alias real agents), the load producers, and a reader token with `data.read`. Put them in the environment only.
5. The evidence directory `docs/evidence/G07/ingest/`, with a README describing what was run, by whom, the approval wording, the spend row and the cap, and which bars were missed.
6. Sampling commands for replicas, consumer lag and the partition count (below).

## Real-Azure runs (OPEN, operator-gated)

Set the secrets in the shell from your secret channel. The values below are placeholders; never paste a real value into a file, a flag or this repository.

```bash
export NS_LOAD_CREDENTIALS_JSON="<json-list-of-load-producers>"
export NS_E2E_PROBE_PRODUCER_ID="<probe-producer-id>"
export NS_E2E_PROBE_PRODUCER_SECRET="<probe-producer-secret>"
export NS_E2E_READER_TOKEN="<reader-token-with-data-read>"
```

The sampling flags take an argument list that is run without a shell, and print JSON on standard output:

- `--replicas-cmd`: `{"edge": 2, "workers": {"ingestion": 3, "projections": 1}}`
- `--lag-cmd`: `{"total": 1200, "partitions": {"0": 300, "1": 300}}` (the `partitions` key is optional)
- `--partitions-cmd`: `4` or `{"partitions": 4}`

Write small operator scripts for these (for example around `kubectl get deployment` and the Event Hubs metrics) and pass them as the placeholders below. A series with no command is recorded as `not_sampled`; nothing is estimated.

The pilot profile (1k events per second):

```bash
NS_LIVE_APPROVED=1 uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py pilot-1k --host https://<edge-host> --environment-label <environment-label> --out docs/evidence/G07/ingest --replicas-cmd "<replicas-command>" --lag-cmd "<lag-command>" --partitions-cmd "<partitions-command>"
```

The enterprise profile (10k events per second):

```bash
NS_LIVE_APPROVED=1 uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py enterprise-10k --host https://<edge-host> --environment-label <environment-label> --out docs/evidence/G07/ingest --replicas-cmd "<replicas-command>" --lag-cmd "<lag-command>" --partitions-cmd "<partitions-command>"
```

The capture-on profile (synthetic content only; measures that capture is shed first while telemetry keeps being accepted). `--capture-setup-cmd` enables a capture policy for the load domain only; `--capture-stats-cmd` prints the capture counters as JSON:

```bash
NS_LIVE_APPROVED=1 uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py capture-on --host https://<edge-host> --environment-label <environment-label> --out docs/evidence/G07/ingest --replicas-cmd "<replicas-command>" --lag-cmd "<lag-command>" --partitions-cmd "<partitions-command>" --capture-setup-cmd "<capture-setup-command>" --capture-stats-cmd "<capture-stats-command>"
```

A host other than loopback is refused (exit 2) unless `NS_LIVE_APPROVED=1` is set and `--environment-label` names the environment. The runner writes one `ingest-e2e/v1` evidence document per run: achieved events per second, accepted, 429 and error counts, edge request p50, p95 and p99, event-to-graph latency for both observation points (catalog and map WebSocket), replicas, partitions and lag over time, and a measured-versus-target table. `meets_target` is data, not a gate: report a miss as a miss. Probe agents stay in the catalog afterwards as inert `draft` entities; say so in the README.

Hand the evidence directory, the environment label, the spend row and the KEDA observations to PRP-66.

## App Service autoscale (optional, off by default)

The hosted demo deploys App Service, not Helm. Both `infra/appservice/main.bicep` and `infra/demo/main.bicep` carry an opt-in Azure Monitor autoscale setting on the plan. Nothing is emitted unless the boolean parameter is true.

- Demo parameters: `enableAppServiceAutoscale` (default false), `appServiceAutoscaleMinInstances` (1), `appServiceAutoscaleMaxInstances` (3), `appServiceAutoscaleDefaultInstances` (1). The App Service module takes the same four as `enableAutoscale` and `autoscale*Instances`.
- Rules: scale out by one instance when average `CpuPercentage` is above 70 over 5 minutes, scale in by one below 30, 5 minute cooldown. The resource is `Microsoft.Insights/autoscalesettings`.
- The plan SKU must be Standard or higher. The demo default `B2` is Basic and does not support autoscale.
- What scales: the api and frontend sites. The api, workers and frontend sites share one plan, and a plan scale-out would replicate the workers site, whose single-writer roles (projections, aggregates) must run once (issue 494). So when the switch is true the template also sets the plan's `perSiteScaling` to true and the workers site's `numberOfWorkers` to 1: the workers site stays on one instance while the plan grows. With the switch false neither property is emitted and the build is unchanged. Per-app scaling needs a Standard, Premium or Isolated plan, and per-app limits do not reduce plan capacity or billing.
- With autoscale on, the api and frontend sites are capped at the max-instances value and the workers site at 1, via per-app scaling (Standard tier or above); `min <= default <= max` must hold or the deploy fails at ARM.
- Autoscale changes the instance count outside the template; a redeploy sets the plan capacity back to the template value until the next evaluation.

This was built and compiled, not deployed. Deploying it is an operator step through the hosted demo flow.

## Roll back

Everything is opt-in, so rollback means unsetting what you set.

```bash
helm upgrade neurosphere infra/helm --reuse-values --set autoscaling.enabled=false --set podDisruptionBudget.enabled=false --set env.WEB_CONCURRENCY=null
helm upgrade neurosphere infra/helm --reuse-values --set-json workers.pools=[] --set workers.roles=<role-list>
docker compose -f docker-compose.yml --profile app up -d --wait
```

- The first line turns off the HPA, the ScaledObject and the PodDisruptionBudgets and drops the process count. With `autoscaling.enabled` false the Deployments return to their fixed `replicas`.
- The second returns to the single `<release>-workers` Deployment; set `workers.roles` to the role list you used before pools.
- The third recreates the compose API without the override, one process again.
- Remove `NS_INGEST_MAX_IN_FLIGHT` and `NS_INGEST_PUBLISH_CONCURRENCY` from the API environment to return to today's behaviour. Reverting the pull request does the same.
- Delete nothing in the catalog: probe agents are inert drafts.
- On App Service set `enableAppServiceAutoscale` back to false and redeploy; the autoscale setting is removed.
