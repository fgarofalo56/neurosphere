### Added
- Hosted profile `everything-on` (PRP-82). It is a new `hostedProfile` parameter on
  `infra/demo/main.bicep` and `infra/appservice/main.bicep`. The default `baseline` renders
  exactly as before. `everything-on` switches on the following on top of the real-tenant mode:
  - the recommendations worker on the archive source;
  - the connector roles;
  - Azure AI Search, when a search service is named;
  - the MCP server on the API host;
  - deployment scan and lifecycle dry-run;
  - the copilot on an approved endpoint.
- The template refuses `everything-on` at what-if if any of these hold: an empty copilot
  endpoint, copilot mode `disabled`, demo data mode, or the synthetic `synthco` customer.
  Nothing is seeded into a hosted environment.
- `hosted_demo.py plan` and `deploy` take `--hosted-profile`, `--search-provider` and
  `--search-service`. They refuse the same combinations before any Azure call.
  `deploy-hosted.yml` passes the repository variables `NS_HOSTED_PROFILE`,
  `NS_HOSTED_SEARCH_PROVIDER` and `NS_HOSTED_SEARCH_SERVICE` only when they are set.
- A signed-in navigation walk, `frontend/tests/hosted/hosted-nav-walk.spec.ts`, which an
  operator runs; it does not run in CI. It opens every navigation entry and every manifest
  route, and records `nav-walk.json`, `build.json` and `copilot.json`. It fails a page in any
  of these cases:
  - it shows an error;
  - it shows a "not configured" message;
  - an API call answers with an unexplained 4xx/5xx;
  - it shows an empty state while its source is connected;
  - it shows no rows and no recorded reason.

  An offline test fails when a manifest route has no expectation.
- `scripts/gates/hosted_profile_evidence.py`, an offline validator for
  `docs/evidence/hosted/<date>-<image-tag>/`. It fails when:
  - a file holds a token, key, host name, GUID or resource id;
  - the walk is incomplete;
  - a `seed.json` is present;
  - the served entry-asset hash differs from the hash in the deployed frontend image, so a
    stale site cannot pass. Its `image-build` subcommand extracts that hash.
- Operator runbook `docs/deploy/hosted-everything-on.md`. No step in it was run by this
  change; the deploy, the signed-in walk and the live copilot turn stay open until an
  operator runs them.
