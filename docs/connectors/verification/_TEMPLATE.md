# Verification: <package-dir>

Copy this file to `docs/connectors/verification/<package-dir>.md` (the package directory name under
`connectors/reference/`) before the descriptor leaves `not_built`. `scripts/connector_estate_check.py`
fails a connector whose file is missing, lacks any heading below, or leaves a section empty or still
holding the `TODO(verification)` line.

Nothing may be invented. Write only what was read from the cited vendor page or observed in a
recorded fixture. A field you did not verify is written as `unknown`, never guessed.

## Source URLs and retrieval date

<!-- The vendor documentation pages this connector relies on, each with the date it was fetched (YYYY-MM-DD). -->

TODO(verification): list each source URL with its retrieval date.

## Endpoints or reports found

<!-- The exact endpoints, reports or exports read, with HTTP method and API version where the vendor states one. -->

TODO(verification): list the endpoints or reports, or write unknown.

## Permissions and admin roles

<!-- The scopes, roles and admin consent a tenant administrator must grant, as the vendor documents them. -->

TODO(verification): list the permissions and roles, or write unknown.

## Licence or plan required

<!-- The vendor plan, licence or entitlement without which the endpoints return nothing. -->

TODO(verification): state the plan or licence, or write unknown.

## Fields used

<!-- Each vendor field the connector reads and what it maps to. Fields not listed here are not read. -->

TODO(verification): list the fields used, or write unknown.

## Latency and granularity

<!-- Documented delay before data appears, and the finest time grain and subject level (tenant, group, user). Unknown lag stays unknown, never zero. -->

TODO(verification): state latency and granularity, or write unknown.

## Rate limits

<!-- Documented quotas, throttling responses and Retry-After behaviour. -->

TODO(verification): state the rate limits, or write unknown.

## Cloud availability

<!-- Availability in Commercial and Government (and any other cloud), as documented. Unsupported combinations are disabled, never rerouted. -->

TODO(verification): state availability per cloud, or write unknown.

## Content fields present and dropped

<!-- Prompt, response or body fields the vendor returns and the connector drops before anything is stored. -->

TODO(verification): list content fields present and dropped, or write unknown.

## Degradation if absent

<!-- What the connector reports when a permission, plan or endpoint is missing: the reason code and the coverage it claims (unknown, not zero). -->

TODO(verification): describe the degraded behaviour, or write unknown.

## Fixtures recorded

<!-- The recorded, scrubbed fixtures under the package's tests/fixtures, with how each was captured. None recorded is a valid answer. -->

TODO(verification): list the fixtures, or write none.
