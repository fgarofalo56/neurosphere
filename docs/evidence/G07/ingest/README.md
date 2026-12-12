# G07 ingest re-measurement on local compose (PRP-84 item 6): run 3, then run 2, then run 1

**Run 3** (2026-12-07, first section) is the final attempt and the only one with any e2e samples. Runs 2 and 1 are kept, both 2026-12-06 and both on a shared Windows laptop with emulators. **Run 2** (next
section) is the baseline-matched re-run with a reader token and a dedicated probe producer. **Run 1
(no reader token)** follows it, unchanged. All data is synthetic. **G07 stays OPEN**, and so do the
real-Azure 1k and 10k runs and the real-Azure e2e latency number (PRP-66).

Every measured number below comes from an `ingest-e2e/v1` JSON file in this directory (or, for the
baseline, `docs/evidence/G07/pilot/`). A few operational figures in the prose are not measurements:
API worker processes seen in the logs, the ingestion checkpoint cadence, the batch size of 25 (the
profile definition) and the seed and grant counts. They are recorded with their source in
`notes/run-observations.json`.

# Run 3: first e2e samples (websocket fixed, worker granted), 2026-12-07

Final bounded attempt. Every number comes from `ingest-e2e-2026-12-07-pilot-1k-<label>.json` in this
directory (labels `local-compose-wc1-u20-run3`, `-wc2-u20-run3`, `-wc4-u20-run3`, `-wc4-u100-run3`),
except the 2026-11-15 baseline, cited from `docs/evidence/G07/pilot/pilot-2026-11-15-users20.json`
(one worker, 20 users, 60 s, `run_profile.py pilot --compose-api`, no probe): 125.49 events/s, 7175
accepted, no errors, edge p50 / p95 / p99 of 210 / 12,000 / 12,000 ms. Runs used `--users N
--spawn-rate N --no-ramp` for 60 s, probe rate 0.5/s, 30 probes, 30 s probe timeout.

## What changed since run 2

- The API image was rebuilt with `websockets` (#497). The `api` log had zero "No supported WebSocket
  library" lines in every run, and the map feed connected (`probe_feed.connected: true` in the wc1
  file), where run 2 got `InvalidStatus`.
- The worker principal now holds domain grants, so the workers container was healthy (no
  `evaluation_pilot_domain_out_of_scope`) and `up --wait` completed.
- The runner preflight (readyz plus a reader-token catalog read) passed in each run.

## Results

Edge latency is per POST request (25 events per batch), measured stage only. Never-arrived and POST
failure counts are out of 30 probes.

| Metric | wc1, 20 users | wc2, 20 users | wc4, 20 users | wc4, 100 users | 2026-11-15 baseline (1 worker, 20 users) |
|---|---|---|---|---|---|
| Events/s | 118.84 | 100.90 | 118.33 | 96.87 | 125.49 |
| Events accepted | 7000 | 6000 | 7050 | 5750 | 7175 |
| Requests total / 429 / error | 280 / 0 / 0 | 240 / 0 / 0 | 282 / 0 / 0 | 306 / 0 / 76 | no errors |
| Edge p50 / p95 / p99 | 610 / 13,000 / 13,000 ms | 490 / 14,000 / 15,000 ms | 460 / 13,000 / 13,000 ms | 11,000 / 30,000 / 30,000 ms | 210 / 12,000 / 12,000 ms |
| e2e catalog samples | 3 | 0 | 0 | 0 | no probe |
| e2e catalog p50 / p95 / p99 / max | 5.484 / 6.141 / 6.141 / 6.141 s | none | none | none | no probe |
| e2e map samples | 3 | 0 | 0 | 0 | no probe |
| e2e map p50 / p95 / p99 / max | 5.984 / 6.906 / 6.906 / 6.906 s | none | none | none | no probe |
| Never arrived, catalog / map | 25 / 25 | 26 / 26 | 28 / 28 | 10 / 10 | no probe |
| Probe POST failures | 2 | 4 | 2 | 20 | no probe |
| Events/s target 1000 met | no | no | no | no | no |
| Event-to-graph p95 <= 5 s met | no (n=3) | no data | no data | no data | no probe |

Worker counts were confirmed from `Started server process` lines in the `api` log (1, 2, 4, 4) and
`/readyz` was `ready` before each run (those logs are not committed).

## Honest reading

- **The 5 s e2e bar failed where it could be measured.** Only the first run (wc1) produced samples:
  3 arrived at each observation point, 25 never arrived within 30 s, and the 3 that did took 5.5 to
  6.9 s. With n=3 the p95 and p99 are just the maximum and are not a distribution. wc2, wc4 and
  wc4-u100 produced zero samples, so there is no e2e number for them and none is inferred.
- **Likely reason (inferred from worker logs, not proven):** the ingestion worker logged `batch
  checkpointed` only about every 20 to 35 s over the whole session (24 lines), so the single compose
  worker drains the Event Hubs emulator far slower than the load fills it. Each run also left a
  backlog of 6,000 to 7,000 events that the next run's probes queued behind, which fits the first
  run being the only one that saw arrivals. Probe events were accepted (202) but not projected within
  the timeout. Projection counters were not available to confirm this. The workers container stayed
  healthy and the WebSocket was accepted.
- **wc4 at 100 users** hit 76 request errors, 20 of 30 probe POSTs failed, and edge p50 rose to 11 s:
  the shared host and emulator are saturated, as in run 2's 100-user stage.
- Events/s stayed near 100 to 120 at every worker count, so more API workers did not raise accepted
  throughput; the limit is downstream or the host, not the API process count. The 1000 events/s
  planning target was not met in any configuration.
- **Map delta caveat:** a map frame is a delta with a node cap, so under load a projected agent can be
  capped out of a frame; the never-arrived map count may include such events. The catalog read does
  not have this issue and tells the same story.
- Local numbers come from one laptop running Cosmos and Event Hubs emulators, the load harness and
  unrelated containers. They are not capacity and not comparable to Azure.
- Run 3 matches the baseline's user count, duration and spawn behaviour but not its harness (different
  runner, a probe, a store-backed producer registry), so comparisons are indicative.

## What was seeded or granted locally

All against the loopback emulators of the local synthetic tenant; no Azure or Entra change. The
emulator volumes were empty at the start, so everything was re-created:

- `make seed-stack SEED_ARGS=--grants-only` with the stack's Entra tenant and the compose default
  worker object id: grants for worker, viewer, analyst, steward, admin and auditor, plus one price
  snapshot. The app profile started after it, so the workers started healthy and needed no restart.
- `sbx_seed_catalog.py --profile small` through the compose `seed` service (127 edges, 119 entities).
- `sbx_grant_operator.py --role admin` for the signed-in principal (`domains=4 customer=synthco`);
  `provision_probe_producer.py` registered producer `e2e-probe` (api run with
  `NS_INGEST_PRODUCER_STORE=true`).
- The reader token was minted to a gitignored file under `temp/` and never printed. The stack was torn
  down with `docker compose --profile app down` (no `-v`). Probe agents remain as inert drafts in the
  persisted emulator volume.

## Not run

- **capture-on:** not run. It needs the capture setting, a retention opt-in, a key mount and an
  approved policy (see run 2); that setup was outside this bounded attempt. OPEN.
- Consumer lag, replica sampling and projection counters: not sampled.
- **G07 stays OPEN**, and so do the real-Azure 1k and 10k runs and the real-Azure e2e latency (PRP-66).

---

# Run 2: baseline-matched load (20 users) with end-to-end probe attempts

Every number below comes from the JSON files named here (all `ingest-e2e-2026-12-06-pilot-1k-<label>.json`
in this directory), except the 2026-11-15 baseline, which is cited from `docs/evidence/G07/pilot/`.

## Headline

- **The edge (POST accepted) path worked cleanly at 20 users**: 0 429s and 0 errors at WEB_CONCURRENCY
  1, 2 and 4, at 101 to 117 events/s. That is below the 2026-11-15 baseline's 125.49 events/s
  (one worker, same 20 users), so there is **no evidence the multi-process edge helped locally**,
  and the 1,000 events/s pilot target was **not met** (`meets_target` false in every file).
- **The end-to-end latency was NOT measured, again.** `samples` is 0 for both observation points in
  all four files, so every e2e percentile and max is null. The reader token now authenticates (the
  catalog route answers; see below), but the pipeline never produced a probe-visible result, and the
  map WebSocket could not connect. Failed bars are failed, not passed; the e2e result is OPEN.
- **The default profile (100 users) at WEB_CONCURRENCY 4 is worse than the 20-user runs** (74.87
  events/s, 30 request errors, p50 20,000 ms), the same overload shape as run 1.

## Results

Edge latency is per POST request (a batch of 25 events) from locust, measured stage only. Probes sent
is 30 in every run. A probe that was not sent (POST failed) is not counted as never arrived.

| Metric | wc1, 20 users | wc2, 20 users | wc4, 20 users | wc4, default profile (100 users, 3 stages) |
|---|---|---|---|---|
| Label (file suffix) | `local-compose-wc1-u20` | `local-compose-wc2-u20` | `local-compose-wc4-u20` | `local-compose-wc4-default` |
| Measured window | 59.271 s | 59.815 s | 59.496 s | 47.081 s (full stage) |
| Events/s | 101.23 | 117.03 | 102.11 | 74.87 |
| Events accepted | 6000 | 7000 | 6075 | 3525 |
| Requests total / 429 / error | 240 / 0 / 0 | 280 / 0 / 0 | 243 / 0 / 0 | 171 / 0 / 30 |
| Edge p50 / p95 / p99 | 770 / 12,000 / 12,000 ms | 770 / 13,000 / 13,000 ms | 450 / 12,000 / 12,000 ms | 20,000 / 30,000 / 30,000 ms |
| e2e catalog p50 / p95 / p99 / max | not measured (0 samples) | not measured (0 samples) | not measured (0 samples) | not measured (0 samples) |
| e2e map p50 / p95 / p99 / max | not measured (0 samples) | not measured (0 samples) | not measured (0 samples) | not measured (0 samples) |
| Probes never arrived, catalog / map | 25 / 25 | 28 / 28 | 27 / 27 | 9 / 9 |
| Probe POST failures | 5 | 2 | 3 | 21 |
| Map feed connected | false (InvalidStatus) | false (InvalidStatus) | false (InvalidStatus) | false (InvalidStatus) |
| Events/s target 1000 met | no | no | no | no |

The default-profile run also has a warm stage (187.57 events/s, 1025 accepted) and a half stage (80.84
events/s, 425 accepted); the throughput falls as the user count rises, as in run 1. Workers per run
were confirmed from the `Started server process` lines in the `api` container log (1, 2 and 4) and
`/readyz` returned `ready` before each run (those log lines are not committed).

Baseline beside it, from `docs/evidence/G07/pilot/pilot-2026-11-15-users20.json` (`run_profile.py
pilot --compose-api`, one worker, 20 users, 60 s, no e2e probe): 125.49 events/s, 7175 events
accepted, no errors, edge p50 / p95 / p99 of 210 / 12,000 / 12,000 ms. Run 2 matches its user count,
duration and spawn behaviour (`--users 20 --spawn-rate 20 --no-ramp`) but not its harness (a different
runner, an added probe, a store-backed producer registry, see below), so the comparison is indicative.

## Why there is no e2e latency (found by inspection, not in the JSON)

1. **Map WebSocket cannot connect on the compose stack.** The `api` container has no WebSocket
   library installed (uvicorn logs "No supported WebSocket library detected"), so
   `/api/v1/realtime/ws` answers HTTP 404 to the upgrade. This is a compose image gap, not a probe
   bug; it means the map observation point cannot be measured locally at all.
2. **Catalog observation point returned nothing.** With the reader token the catalog route works (a
   seeded sandbox agent read returned 200), but the workers did not create the probe agents. The
   projection worker's readiness counters showed every draft-agent candidate as out of scope (the
   load and probe events use a domain the workers have no grant over), and its log showed candidates
   quarantined as out of scope. Re-seeding the sandbox catalog and restarting the workers did not
   change that, and the probe was pointed at the seeded domain `commercial:synthco:sandbox:domain:dom-001`
   (`--probe-domain`) in every run. I stopped after about four attempts, as instructed. These counters
   are observations from the running stack and are not in the committed JSON.
3. **Probe/server contract mismatch (probable runner or probe bug, reported not fixed).** For a
   non-existent entity the catalog route answers **403** (`reason: target_unresolved`), not 404,
   because authorization is resolved first. `CatalogEntityReader.entity_visible` in
   `tests/load/ingest_e2e/probe.py` treats only 404 as "not yet visible" and calls
   `raise_for_status()` otherwise, so even once the agent exists the poll would count 403s as errors
   until the entity is readable. The 403s were seen repeatedly in the `api` log.
4. The workers' `evaluation` role was unhealthy (`evaluation_pilot_domain_out_of_scope`), so the
   `workers` container reported unhealthy and `docker compose up --wait` exited 1 after all other
   services were healthy; the ingestion and projection roles still ran. Not in the JSON.

## Honest reading

- Emulators and a shared host: the Event Hubs, Cosmos and Azurite emulators plus about 20 unrelated
  containers (the `atlas` and `claude-tools` stacks) shared the laptop CPU and memory with the API,
  the load generator and the probe. The p95 and p99 of 12 to 13 s (and the 30 s cap in the 100-user
  run) are the bimodal tail seen in the baseline too; local numbers are not product capacity and say
  nothing about Azure.
- WEB_CONCURRENCY 1, 2 and 4 at 20 users are within run-to-run noise of each other (101.23, 117.03,
  102.11 events/s); single runs, no repeats, so no scaling claim is made in either direction.
- Map-point delta caveat: delta frames carry only the newest `MAX_DELTA_SUBJECT_NODES` (50) agent and
  model nodes, so `map_delta` would be a lower bound on arrivals under load. Moot here: the feed never
  connected.
- The `meets_target` flags for events/s and e2e are false in every file. Nothing was tuned.

## What was set up locally (and what was granted)

- Entra tenant and client ids came from the main checkout's gitignored env file and were exported only
  so the compose API validates real tokens; they are not in any committed file. The reader/admin token
  was minted with `az account get-access-token` straight to a gitignored file under `temp/` and was
  never printed. No Azure or Entra change was made.
- **Local policy grant:** `scripts/sandbox/sbx_grant_operator.py --role admin` for the signed-in
  principal, against the loopback Cosmos emulator only (output: `operator grant created: role=admin
  domains=4 customer=synthco`). Without it the token got 403 on the producers admin route. The
  sandbox catalog seed (`docker compose --profile seed run --rm --build seed`) was also run once;
  it adds entities, edges and role grants for the synthetic tenant (output: 127 edges, 119 entities,
  6 grants) and deletes nothing.
- **Config change needed for a dedicated probe producer:** the compose default has the producer store
  off (`NS_INGEST_PRODUCER_STORE=false`), so the admin producers API returns 503. The `api` was
  recreated with `NS_INGEST_PRODUCER_STORE=true` (an existing compose variable) in every run, and
  `provision_probe_producer.py` registered producer `e2e-probe`, separate from the load's `dev-ingest`.
  Run 1 had the store off, so the producer-store refresher is an extra difference from run 1.
- The load producer is the documented throwaway `dev-ingest` (`docs/runbooks/ingest.md`).
- Probe agents posted are inert drafts left in the emulator if any were created; no emulator data was
  deleted and the stack was stopped with `docker compose --profile app down` (no `-v`).

## Not run

- **capture-on:** not run. Active capture needs the `interaction_capture` stored setting, a customer
  retention policy that opts in to bodies, a key-wrapper (local key file mounted into the `api`
  container, as the north-star profile does) and an approved capture policy, followed by an `api`
  restart. The compose `/readyz` showed `interaction_capture` disabled. That is more setup than a
  single `--capture-setup-cmd`, and I did not build it, so no capture shed-order number exists. OPEN.
- Consumer lag and replica sampling: not sampled (no commands). Partition count 4 is recorded from the
  emulator config.
- **Real Azure:** nothing ran on real Azure. G07, the 1k and 10k profiles, the real e2e latency and
  KEDA behaviour are OPEN (PRP-66).

---

# Run 1 (no reader token)

Environment label: **local compose, emulators, shared Windows laptop**. Not capacity evidence. All
data is synthetic. Targets are planning targets, measured and never guaranteed. **G07 stays OPEN.**
Real-Azure runs of the 1k and 10k profiles, the real-Azure e2e latency number and the capture-on
profile on real Azure are **OPEN** (operator-gated, PRP-66).

## What ran

- Date 2026-12-06, git sha `f74ef007d9f4add5ddf75bbd6d86169c9e468d87` (PRP-84 integration branch with
  items 1, 2, 4 and 5), recorded in each JSON file as `git_sha`.
- Host: Windows 11 laptop, Docker Desktop, Event Hubs, Cosmos and Azurite emulators from
  `docker compose --profile app up -d --wait --build`. Unrelated container stacks (atlas, claude-tools:
  about 20 containers) were running on the same host throughout, so CPU and memory were shared.
  The load generator (locust subprocess) and probe ran on the same host.
- API: the compose `api` container, recreated for each run with
  `docker-compose.yml` plus `tests/load/ingest_e2e/compose.multiworker.yml` and
  `NS_API_WEB_CONCURRENCY` set to 1, 2 or 4. `docker compose logs api` showed 1, 2 and 4 "Started
  server process" lines respectively, and `/readyz` returned `ready` before each run.
- Command per run: `run_ingest_e2e.py pilot-1k --host http://127.0.0.1:8000 --environment-label
  local-compose-wc<n> --out docs/evidence/G07/ingest` (the runner names every file
  `ingest-e2e-<date>-pilot-1k.json`; they were renamed with a `-wc<n>` suffix).
- Profile `pilot-1k`: 100 locust users at full rate (stages 25, 50, 100 users), 60 s in total, probe rate 0.5 per second.
- Credentials: the only producer the compose `api` registers is the documented dev producer
  `dev-ingest` (`infra/dev/ingest-producers.dev.json`); it was used for both load and probe. No
  secret value is in any committed file.

## Two limits of this run that shape every number below

1. **No real reader token.** The compose `api` validates Entra tokens and has no local token issuer
   reachable from outside the container, so `NS_E2E_READER_TOKEN` was a non-secret placeholder. The
   catalog read and the map WebSocket both failed authentication (`probe_feed.failure` =
   `InvalidStatus` in each file). **No e2e latency was measured**: `samples` is 0 and the percentiles are
   null for both observation points. Obtaining a real token would need an Entra sign-in against a real tenant, which
   was out of scope for a no-cloud-calls local run. The e2e result is therefore OPEN locally as well.
2. **One producer, shared by load and probe.** The probe posts as `dev-ingest`, the same producer as the
   load, so probe POSTs compete with the load for the per-producer limiter (20 rps, burst 40, per
   process) and for the same overloaded emulator. 23 to 24 of 30 probe POSTs failed in each run
   (`probe.post_failures`).

## Results, pilot-1k, this run (measured stage = full-rate stage, 100 users)

Edge latency is per POST request (a batch), from locust. The 30,000 ms p95 and p99 are almost
certainly a client-side request timeout cap (the JSON does not state the cause).

| Metric | WEB_CONCURRENCY 1 | WEB_CONCURRENCY 2 | WEB_CONCURRENCY 4 |
|---|---|---|---|
| Evidence file | `ingest-e2e-2026-12-06-pilot-1k-wc1.json` | `...-wc2.json` | `...-wc4.json` |
| Workers confirmed in logs | 1 | 2 | 4 |
| Achieved events/s (full stage, 47.6 to 47.7 s) | 60.89 | 55.02 | 57.65 |
| Events accepted (full stage) | 2900 | 2625 | 2750 |
| Requests total / 429 / error (full stage) | 215 / 61 / 38 | 173 / 18 / 50 | 168 / 0 / 58 |
| Error types | http_429 61, no_response_connection_or_timeout 38 | http_429 18, no_response_connection_or_timeout 50 | http_503 1, no_response_connection_or_timeout 57 |
| Edge request p50 / p95 / p99 | 19,000 / 30,000 / 30,000 ms | 22,000 / 30,000 / 30,000 ms | 21,000 / 30,000 / 30,000 ms |
| Warm-stage events/s (25 users) | 420.31 | 176.14 | 349.80 |
| e2e catalog_visible p50 / p95 / p99 / max | not measured (0 samples) | not measured (0 samples) | not measured (0 samples) |
| e2e map_delta p50 / p95 / p99 / max | not measured (0 samples) | not measured (0 samples) | not measured (0 samples) |
| Probes never arrived (catalog / map) | 7 / 7 | 7 / 7 | 6 / 6 |
| Probes sent / probe POST failures | 30 / 23 | 30 / 23 | 30 / 24 |
| Map feed connected | false (InvalidStatus) | false (InvalidStatus) | false (InvalidStatus) |
| measured_vs_target `meets_target` (events/s, e2e catalog, e2e map) | false, false, false | false, false, false | false, false, false |

The "never arrived" counts are the probes whose POST succeeded (30 sent minus the failed POSTs) but
that were never observed. Because the reader token was invalid, they say nothing about the pipeline.

## Baseline beside it: 2026-11-15, one worker, 20 users

From `docs/evidence/G07/pilot/pilot-2026-11-15-users20.json` and `pilot-2026-11-15-users20-skew200.json`
(`measured` block), run by `run_profile.py pilot --compose-api`, 60 s, 20 users, no e2e probe.

| Metric | 2026-11-15 skew 50 | 2026-11-15 skew 200 |
|---|---|---|
| Achieved events/s | 125.49 | 120.05 |
| Events accepted | 7175 | 7175 |
| Error counts | none | none |
| Edge request p50 / p95 / p99 | 210 / 12,000 / 12,000 ms | 220 / 13,000 / 13,000 ms |

## Honest reading

- **The bar failed in every run.** The pilot target is 1,000 events/s; the best full-stage figure
  here is 60.89 events/s. `meets_target` is false for events/s in all three files. The e2e bars were
  not measured (see above), so they are not met either; they are OPEN, not passed.
- **These runs are not comparable to the baseline and are worse than it.** This run drove 100 users
  (the `pilot-1k` profile) against one producer and one emulator; the baseline drove 20 users. Past a
  small number of users the emulator and the per-producer limiter saturated: edge p50 sat near 20 s
  and the tail hit the 30 s timeout, with 38 to 58 requests getting no response. The baseline's
  125 events/s at p50 210 ms was a gentler load. Do not read this as a regression of the multi-process
  edge, nor as evidence it helps.
- **WEB_CONCURRENCY 1, 2 and 4 are indistinguishable here** (60.89, 55.02, 57.65 events/s). The
  limiting factor is the single Event Hubs emulator and the shared host, not the number of edge
  processes. Each process also has its own token bucket, so more workers also change the 429 mix
  (61, 18, 0), which makes the three rows not a clean scaling series. Single runs, no repeats: the
  differences are within what one noisy laptop run can show.
- The shared host (about 20 unrelated containers running), the Event Hubs emulator's throttling, and the
  client sharing the machine all depress the numbers. Local numbers are **not product capacity**; nothing here predicts
  Azure behaviour. In the wc4 run the `half` stage accepted 0 events (stage detail in the JSON), consistent with the emulator stalling.
- **Map-point caveat.** Delta frames on the map WebSocket carry only the newest
  `MAX_DELTA_SUBJECT_NODES` (50) agent and model nodes. Under load a probe agent can be pushed out of
  the cap, so `map_delta` would be a lower bound on arrivals; `catalog_visible` is not subject to the cap. (Moot here:
  the feed never connected.)
- Probe agents posted in these runs are inert draft entities left in the local Cosmos emulator
  (`probe.agent_cleanup_note`); no emulator data was deleted.

## Not run

- **capture-on profile:** not run. Its `--capture-setup-cmd` has to enable a capture policy for the
  load domain through the authenticated admin API (and `/readyz` shows `interaction_capture` disabled
  in the compose composition), which needs the same Entra token that was unavailable. OPEN.
- **Consumer lag and replica sampling:** not sampled (no commands supplied; the emulator exposes no lag).
  Partition count 4 was recorded from the emulator config.
- **Real Azure:** nothing here ran on real Azure. The 1k and 10k profiles, the real e2e latency and KEDA
  behaviour are OPEN (PRP-66). G07 stays OPEN.

## Reproduce

```
NS_ENTRA_TENANT_ID=<any-guid> NS_ENTRA_CLIENT_ID=<any-guid> docker compose --profile app up -d --wait --build
NS_API_WEB_CONCURRENCY=2 docker compose -f docker-compose.yml -f tests/load/ingest_e2e/compose.multiworker.yml --profile app up -d --wait api
uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py pilot-1k --host http://127.0.0.1:8000 --environment-label local-compose-wc2 --out docs/evidence/G07/ingest
docker compose --profile app down
```

A meaningful e2e run additionally needs a reader token the API accepts (`NS_E2E_READER_TOKEN`) and a
dedicated probe producer registered separately from the load producer.
