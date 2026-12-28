# Runbook: quarantine

Event Hubs has no built-in dead-letter queue, so the ingestion worker quarantines explicitly. A message the worker cannot accept is written to a blob container instead of being dropped, with one closed reason code and never a free-text message (a message can carry a prompt). A quarantine record holds ids, the reason, the attempt count and a body-free payload or its hash and size.

## Reasons

| Reason | Meaning |
|--------|---------|
| `invalid_wire` | Not JSON, not a hub message, or the wrong wire shape. |
| `depth_exceeded` | JSON nesting over the shared limit. |
| `invalid_schema` | The data violates the telemetry or cost contract, holds the character U+0000 in a value or key, or a store refused the document. |
| `unsupported_schema_version` | Unknown major schema version or unknown fields (usually a newer producer). |
| `body_field_present` | A prompt or response field survived the edge. |
| `cloud_mismatch` | The message cloud differs from the worker's cloud. |
| `retry_budget_exhausted` | A sink kept failing transiently. |

## Reading quarantine

A customer-level administrator (customer-level `config.manage`, the same gate as producers) can read it. Without it the answer is 403 with a denial record.

- Page: the admin console Quarantine page, route `/admin/quarantine`. It lists and filters records, explains each reason in one line and shows the replay command. It has no replay button.
- API: `GET /api/v1/admin/quarantine` with optional `reason`, `date` (`YYYY-MM-DD`), `limit` (default 50, max 200) and `cursor`. The answer is `{items, next_cursor, truncated}` and each item is `{doc_id, reason, attempts, quarantined_at, source_id, event_id, replayed}`. `GET /api/v1/admin/quarantine/{doc_id}` returns one record. A `doc_id` is a 64 character lowercase hex digest; anything else is refused before storage is touched.
- Visibility: the deployment is single customer. A record is shown when its `customer_id` is yours or empty (an unparseable event has no customer, and is the one most worth seeing).

## Settings

| Variable | Default | Meaning |
|----------|---------|---------|
| `NS_QUARANTINE_CONTAINER` | `ns-quarantine` | Blob container. The worker writes it and the api reads it, so both need the same value. |
| `NS_QUARANTINE_STORAGE_ACCOUNT` | unset | Storage account for hosted use (managed identity). |
| `NS_QUARANTINE_LIST_MAX_BLOBS` | `5000` | Most blobs one list request examines. When it stops there the answer sets `truncated` to true; narrow with `reason` or `date`. |

With the store unconfigured the routes answer 503 `quarantine_unconfigured` and the `quarantine_reader` component is `disabled`. It never blocks readiness.

The hosted template (`infra/demo/main.bicep`) sets both variables on the api and the workers and gives the api identity Storage Blob Data Reader on the container. If the page answers 503 on a hosted site, check that the api site has `NS_QUARANTINE_STORAGE_ACCOUNT`.

## Local and hosted

- Local compose (`NS_ENV=local`): Azurite through the blob connection string that the compose bootstrap builds for the `api` and `workers` services. Both set `NS_QUARANTINE_CONTAINER`.
- Hosted: managed identity on `NS_QUARANTINE_STORAGE_ACCOUNT`. Storage keys are refused outside `local`.

## Replay

Replay is a command line action, not an API or page action. It re-injects a record through the same pipeline the normalizer runs (validation, redaction re-check, dedupe, sinks) and writes a replay marker only after the event was accepted. Run it where the quarantine store is reachable with the same settings as the worker.

```bash
python scripts/replay/replay.py list --reason invalid_schema
python scripts/replay/replay.py inspect <doc_id>
python scripts/replay/replay.py replay --id <doc_id> --dry-run
```

`--dry-run` validates against in-memory fakes and writes nothing. Replay also accepts `--reason`, `--customer` and `--date` selectors instead of `--id`. Exit codes: 0 ok, 1 refused or failed, 2 bad arguments.

A record that was fixed at the source (a newer schema, a wrong cloud) is replayable. A record that is simply wrong stays in quarantine as evidence.
