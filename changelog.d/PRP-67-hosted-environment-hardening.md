### Added
- App Service parameters `probeCosmosUrl`, `probeEventHubsHostPort` and `probeBlobHostPort`
  and Helm values `probes.cosmosUrl`, `probes.eventHubsHostPort`, `probes.blobHostPort` and
  `probes.required` set the API's `/readyz` dependency targets (`NS_PROBE_*`). With
  `probes.required: true` the chart refuses to render when a value is empty or names
  localhost (PRP-67, PR #451).
- Hosted smoke checks that an unauthenticated POST to the ingest edge answers 401.
- A refused `hosted_demo.py` run writes a `<date>-<command>-refused` evidence file (exit
  code still 2, nothing changed, identifiers withheld).
- `docs/deploy/hosted-demo.md` sections on probe settings and accepted exceptions
  (Log Analytics 1 GB daily quota floor, public Log Analytics endpoints, the two-pass
  identity restart).

### Changed
- **Helm upgrade note:** the chart now requires `env.NS_ENV` (like `env.NS_CLOUD`); a release
  whose values do not set it fails to render. Set `prod` for a hosted install, `local` only for a
  dev cluster. Before this, an install without it ran as local and probed the emulators on
  localhost (#452).
- App Service sites build their app settings with unique names, so a key repeated in
  `apiAppSettings` (or the workers and frontend equivalents) overrides the generated value
  instead of appearing twice (#454). The Helm `probes.required` localhost check matches the
  host exactly (`localhost`, `127.0.0.1`, `::1`).
- A hosted teardown that leaves the resource group for the platform (the Defender system topic
  is still live) now reports `PARTIAL` and exits 4; run teardown again later to finish (#453).
  Hosted smoke and az error output also withhold the known resource group, site, subscription,
  deployment and tenant names.
- Outside `NS_ENV=local`, `/readyz` reports `probe_unconfigured` for an unset
  `NS_PROBE_*` setting instead of probing the emulator on localhost. Local behaviour is
  unchanged.
- App Service sites emit `publicNetworkAccess: Enabled` explicitly, so a redeploy resets
  a site someone set to `Disabled`.
- Hosted teardown classifies the Defender for Storage Event Grid system topic of the demo
  storage account as `platform_managed`: it is never deleted by the script, the storage
  account is deleted, and the resource group is left until the platform removes the topic.
  Unknown foreign resources still refuse.
- `hosted_demo.py plan` and `deploy` refuse a budget start date that is not the first of a
  month (`yyyy-MM-01T00:00:00Z`; a bare `yyyy-MM-01` is completed).
- Hosted smoke: the `/readyz` not-proxied check needs exactly 404 on `/readyz` and
  `/readyz/`, the `HealthCheckStatus` read retries up to three times, and az error text is
  scrubbed with a word allowlist.
- Removing hosted register rows also deletes them from the Cosmos register.

### Security
- The hosted sandbox seed and grant scripts end Azure, httpx and OS errors with a one-line
  `REFUSED` or `FAILED` message naming only the exception type, never a traceback or the
  error text. A malformed Key Vault response is refused cleanly.
- The hosted sandbox credential guard refuses when `AZURE_CLIENT_SECRET` is set; hosted
  access is Entra only (use `az login`).
