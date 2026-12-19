# neurosphere-connector-openai-enterprise

Estate connector for ChatGPT Enterprise (kind `openai_enterprise`, mode `read`). **Not built.**

On 2026-12-19 OpenAI's Help Center documented a Compliance API for ChatGPT Enterprise and Edu
workspaces (workspace-scoped Admin key, 30-day retention), but gave no endpoint path, and the Admin
API reference it links to answered 403. No ChatGPT Enterprise usage, analytics or custom GPT
inventory API was found. The descriptor stays `not_built` with a dated reason. The package makes no
network call and builds no guessed endpoint.

Not covered: workspace users, usage, custom GPT inventory, audit and authentication logs. The
OpenAI API platform usage and costs API reports API use, not ChatGPT Enterprise, and is not used.
Conversation message logs are content and are never requested.

To close the gap: the Admin API reference paths and event schemas, read by an authorized workspace
admin and recorded in `docs/connectors/verification/openai-enterprise.md`, an Enterprise or Edu
workspace with an Admin key created by its owner, then a follow-up PRP.
