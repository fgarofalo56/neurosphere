# neurosphere-connector-cursor

Estate connector for Cursor (kind `cursor`, mode `read`). **GAP: not built.**

On 2026-12-19 the Cursor admin API documentation URLs (`https://docs.cursor.com/account/teams/admin-api`
and `https://cursor.com/docs/account/teams/admin-api`) answered with 308 redirects, the last one to an
unrelated domain. Redirected or third-party content is not Cursor documentation, so it was not
fetched or used. With no verifiable official documentation the descriptor stays `not_built` with
reason "no verifiable official documentation found (docs URL redirects off-domain)". The package
makes no network call, and no scraper, browser automation, endpoint agent or undocumented
endpoint will be built.

To close the gap: an official, non-redirected cursor.com page that documents an admin or analytics
API usable with a team admin credential, its auth, plan, granularity, rate limits and terms, an
entry in `docs/connectors/verification/cursor.md`, then a follow-up PRP. Details are in that file.
