# G07 ingest re-measurement on local compose, WEB_CONCURRENCY 1, 2 and 4 (PRP-84 item 6)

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
