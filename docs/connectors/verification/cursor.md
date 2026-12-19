# Verification: cursor

Connector kind `cursor` (PRP-123). Status date: 2026-12-19. Outcome of the design's unverified
assumption U-14 ("Cursor has an admin or analytics API for teams"): **not verified. Cursor stays
GAP and the descriptor stays `not_built`** with the reason "no verifiable official documentation
found (docs URL redirects off-domain)". Nothing on this page comes from memory, from third-party
sites or from redirected content.

## Source URLs and retrieval date

All requested 2026-12-19. None returned Cursor documentation.

| URL | Result |
|---|---|
| https://docs.cursor.com/account/teams/admin-api | 308 redirect to https://cursor.com/docs |
| https://cursor.com/docs/account/teams/admin-api | 308 redirect to an unrelated domain (docs.grok.com); not followed |
| https://cursor.com/docs | 308 redirect to the same unrelated domain; not followed |

The unrelated domain is not a Cursor property, so its content is not used as evidence here.

## Endpoints or reports found

not found. No Cursor admin, analytics, usage or spending endpoint is verified. The earlier
`docs/connectors/coverage.md` note that an admin API page exists was never reviewed for content
and is not evidence.

## Permissions and admin roles

not found (unknown): token type, scopes and team-admin role are not verified.

## Licence or plan required

not found (unknown): the Cursor plan an admin API needs is not verified.

## Fields used

None. No field is read because no endpoint is built.

## Latency and granularity

not found (unknown). Unknown stays unknown, never zero.

## Rate limits

not found (unknown).

## Cloud availability

not found (unknown). Cursor is not an Azure Government service; the descriptor lists Commercial
only and calls nothing.

## Content fields present and dropped

None. The connector makes no request, so it receives no prompt, code or chat content. A content
path would be a separate PRP through the capture policy (PRP-103).

## Degradation if absent

The descriptor reports `not_built` with the reason above. The coverage page shows GAP. The
connector never substitutes an inferred or estimated number. Closing the gap needs an official,
non-redirected cursor.com page that documents the admin API (auth, plan, granularity, limits,
terms) and an admin-authorized team; recorded OPEN, handed to a follow-up issue.

## Fixtures recorded

none.
