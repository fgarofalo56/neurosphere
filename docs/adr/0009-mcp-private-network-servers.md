# ADR-0009: Private-network MCP servers (per-server SSRF override)

- Status: Accepted
- Date: 2026-12-21
- Deciders: Owner (product), via orchestrator session
- Relates to: PRP-69, issue #115, PRP-22 (clarification 10), PRP-48 (`config.manage` at deployment scope), `docs/security/threat-model.md` (A4, AC-3), `docs/security/dfd/ssrf.md` (defence S4)

## Context

The external MCP client refuses every server whose host resolves to a private, loopback, link-local, CGNAT or metadata address, and there is no override (`packages/core/neurosphere_core/mcp/ssrf.py`, module docstring and the `_V4`/`_V6` tables; `vet_target` refuses the whole target when any resolved address is blocked). PRP-22 clarification 10 deferred the override and filed it as #115. A customer whose MCP server sits behind a private endpoint or inside its VNet cannot register it at all.

What the code looks like today:

- `new_registration` (`packages/core/neurosphere_core/mcp/registry.py`) refuses blocked hostnames and blocked IP literals at registration and checks the Government boundary; DNS is not consulted at registration.
- `vet_target` resolves once per connection through the injectable `Resolver`, refuses when any answer is blocked, and returns a `VettedTarget`; `PinnedNetworkBackend` (`services/api/neurosphere_api/mcp/client/transport.py`) connects only to those addresses and never resolves again. That is the DNS-rebinding defence.
- `GuardedTransport` refuses any request off the exact registered URL, so redirects are never followed (there is no second hop to vet).
- `RegisteredServer` (`packages/core/neurosphere_core/mcp/models.py`) is frozen and `extra="forbid"`; its id is derived from the exact normalised URL and the URL is immutable (the store's `update` changes only `display_name` and `status`).
- `McpClientPolicy` carries only the cloud and the Government host suffixes, and is built in `services/api/neurosphere_api/runtime/builders/planes.py` (`_mcp_admin`) from the cloud alone.
- Hostname rules in `packages/core/neurosphere_core/mcp/urls.py` refuse `.internal`, `.local`, `.home.arpa`, `.arpa` and single-label names before DNS.
- The threat model names private endpoints (Cosmos, Key Vault, Event Hubs) as SSRF targets (AC-3), and DFD defence S4 blocks private ranges outright. An override must not reopen the deployment's own data plane.

## Options and decision per question

Each row lists the options the owner was offered and the one chosen. Rows 3, 4 and 7 kept the PRP default; the owner did not change them.

| # | Question | Options considered | Decision |
|---|----------|--------------------|----------|
| 1 | Override shape | (a) per server: the exact registered host plus a bounded list of CIDRs it may resolve into; (b) one deployment-wide private CIDR allowlist; (c) a per-server "allow private" flag | (a). (b) lets every registered server reach every listed range; (c) has no address bound at all. |
| 2 | Ranges an override may open | (a) RFC 1918 (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16) and fc00::/7 only; (b) also CGNAT 100.64.0.0/10; (c) any non-public range | (a). CGNAT 100.64.0.0/10 is not included. |
| 3 | Hostname rules (`.internal`, `.local`, single-label names) | unchanged; overridable per server | Unchanged. The override relaxes address checks only; the administrator registers a name outside the reserved suffixes. |
| 4 | IP-literal URLs inside a private CIDR | allow; refuse | Refuse. A DNS name keeps SNI and certificate verification against a name (`transport.py` module docstring). |
| 5 | DNS rebinding | keep resolve-once-and-pin; re-resolve per request | Keep (follows from the shipped design, not an owner choice). |
| 6 | Approval and permission | (a) one deployment-scope administrator holding `config.manage` (PRP-48), as a separate audited operation; (b) a new permission (Tier-2 append to `permissions.py`); (c) maker-checker, a second administrator approves | (a). No new permission and no maker-checker. (b) and (c) were considered and rejected: (b) adds a permission that only the same deployment administrators would hold; (c) adds a second approval flow for a setting that is already behind a deployment switch the operator controls. |
| 7 | Deployment switch | env setting, default off; stored setting (PRP-45 store); none | An `NS_`-prefixed boolean in the API runtime settings, default off: `NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED`. A stored switch is a follow-up. |
| 8 | Government boundary | (a) unchanged: the override must also pass `check_boundary`; (b) the override exempts the host from the boundary; (c) feature disabled in Government | (a). Allowed in Government, but `check_boundary` still runs on every connection and at set time; the override never bridges Government to Commercial. |
| 9 | Overlap with the deployment's own private endpoints | (a) document it and rely on the egress allowlist plus the exact-host bind; (b) refuse CIDRs that overlap an operator-declared reserved list | (a) in this PRP. (b) is the stronger option and is filed as a follow-up issue; the app does not know its own subnet ranges today. |

## Decision

### Shape and binding

A server may carry one `PrivateNetworkOverride`: `host` (the server's exact normalised host), `cidrs` (1 to 8 networks), `set_by` (actor pseudonym) and `set_at`. It is stored on the `RegisteredServer` document as the optional field `private_network` (default `None`, so documents written before this ADR load unchanged).

- The override's `host` must equal the server's host after normalisation (lowercase, one trailing dot removed). The model refuses a document where they differ, so an out-of-band edit fails validation instead of widening anything.
- The URL of a registered server is immutable and the server id is derived from it. A different URL is a different registration with a different id and no override. In that sense changing the URL clears the override; there is no path that carries an override from one server to another.
- At connect time the override is used only for the server it is stored on, and only when the connection host equals the stored host.
- IP-literal servers cannot carry an override (row 4).

### Ranges

Overridable ranges: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 and fc00::/7.

Never overridable, even when inside a listed CIDR: instance metadata (169.254.169.254 and fd00:ec2::254), the Azure platform address 168.63.129.16, loopback, link-local, unspecified, multicast, broadcast, documentation, benchmarking, reserved and CGNAT ranges, IPv4-compatible and SIIT-translated IPv6, NAT64 (64:ff9b::/96 and 64:ff9b:1::/48) whatever the embedded address, 6to4, Teredo and the SRv6 SID block. In practice an address is let through by the override only when it is inside one of the four overridable ranges, inside one of the server's CIDRs, and not fd00:ec2::254.

Set-time checks on each CIDR (`invalid_private_network_override` unless noted):

- parses as an IPv4 or IPv6 network in strict form (no host bits set) with no zone id (`%`);
- at most 8 CIDRs, no duplicates, at least one;
- IPv6 prefix length at least /48 (IPv4 prefixes are bounded by the ranges themselves: /8, /12 and /16 at the widest);
- inside one overridable range and not overlapping any never-overridable network, else `private_network_cidr_refused` (`forbidden`). This refuses 0.0.0.0/0, ::/0, 100.64.0.0/10, 169.254.0.0/16, fd00::/8 (contains fd00:ec2::254) and anything wider than an overridable range.

### Connect-time vetting (DNS rebinding)

`vet_target(url, resolver, override=...)` still resolves once per connection and pins the transport to the vetted answers. With an override for this host, each resolved address (IPv4-mapped IPv6 judged as its IPv4 address, as today) must be either public, or inside the server's CIDRs and the overridable ranges and not never-overridable. If any address fails, the whole target is refused with `ssrf_blocked_address`, exactly as without an override. A name that answers public at one connection and private at the next is judged at each connection on what it answers then; a private answer outside the CIDRs is refused, and a mix of public and in-CIDR answers is allowed because every address passed. The transport connects only to the vetted addresses, so a second lookup cannot redirect the socket. Redirects are still never followed (`GuardedTransport`).

Set-time validation alone is not the defence; the same range and CIDR checks run on every resolved address at every connection.

### Deployment switch

`NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED` (boolean, default `false`; read by `McpClientSettings` in `services/api/neurosphere_api/runtime/settings.py`) sets `McpClientPolicy.private_network_enabled`. An unreadable value means off.

- Switch off: setting an override is refused with `private_network_disabled` (`forbidden`, audited); any stored override is ignored at connect time, so behaviour is byte-for-byte the pre-ADR behaviour; the server view reports `private_network_enabled: false` and `private_network_active: false`. Clearing still works, so an administrator can remove a stored override at any time.
- Switch on: stored overrides apply as described above.

### API, permission and audit

Routes under `/api/v1/mcp/admin` (same router, same dependency as the other MCP admin routes):

| Method | Path | Body | Notes |
|---|---|---|---|
| PUT | `/servers/{server_id}/private-network` | `{"host": "...", "cidrs": ["..."]}` | `If-Match` required; returns `ServerView` with a new ETag |
| DELETE | `/servers/{server_id}/private-network` | none | `If-Match` required; returns `ServerView` |

- Permission: deployment-scoped `config.manage` through `require_deployment_admin` (PRP-48). It runs as a route dependency before any registry read, so a caller without it gets the same 403 for a real and an unknown server id.
- Concurrency: `If-Match` is honoured like `PATCH /servers/{server_id}`; a stale ETag is `stale_version` `server_modified`.
- Audit: operations `mcp.server.private_network.set` and `mcp.server.private_network.clear` on the existing `<customer>.mcp-admin` chain through `run_audited_mutation` (before record, after record, a failed record on refusal). The records name the server id. The set records carry the requested host and the CIDR count in the outcome detail (`<code>:host=<host>:cidrs=<n>`) and a SHA-256 digest of the requested host and CIDR list as `target_version`; the audit content guard admits only short machine codes in the detail, so the ranges themselves live on the server record. No URL path, resolved address, credential or upstream body is recorded.
- `ServerView` gains `private_network` (host, CIDRs, `set_by`, `set_at` or `null`), `private_network_enabled` (the deployment switch) and `private_network_active` (an override is stored and the switch is on).
- No other path writes the field: the store's `update` changes only `display_name` and `status`, sync and approval transitions copy the field unchanged, registration creates servers without it, and the copilot, the MCP resource server and the action executor do not import the admin service.

New stable error codes in `neurosphere_core.mcp.errors`: `private_network_disabled` (`forbidden`), `private_network_cidr_refused` (`forbidden`), `invalid_private_network_override` (`invalid_schema`).

### Government

Allowed. `check_boundary` runs when the override is set and on every connection, before `vet_target`, as it does today. A Government deployment never reaches a host outside `government_host_suffixes`, and never a Commercial host, whatever the override says.

### Overlap with the deployment's own private endpoints

The application does not know the CIDRs of its own Cosmos, Key Vault or Event Hubs private endpoints. This ADR relies on the exact-host bind (only the registered name's answers are judged, and only for that server), on the administrator choosing narrow CIDRs, and on the network egress allowlist the operator configures (`docs/runbooks/mcp-private-network.md`). A reserved-CIDR list that refuses overlapping overrides is the stronger control and is a follow-up.

## Env vars for the operator

| Name | Default | Meaning |
|---|---|---|
| `NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED` | `false` | Turns on per-server private-network overrides for external MCP servers. Off: overrides cannot be set and stored ones are ignored. |

## Consequences

- Private MCP servers become usable without touching the defaults: with the switch off, nothing changes.
- An administrator with deployment `config.manage` can point a registered name at a private range. Combined with a mistaken CIDR or a hostile DNS answer inside that range, the API could reach other hosts in that CIDR on the server's port. The mitigations are the bounded CIDR list, the exact-host bind, per-connection vetting, the audit trail and the egress allowlist; row 9 (b) would narrow it further.
- The network path (NSG rule, Helm `networkPolicy.egressAllowlist` entry, private DNS zone) is an operator step the product does not perform.
- Reverting the feature: clear every override first. A document that still carries `private_network` fails validation on code without this field (`extra="forbid"`).
- Real-DNS refusal (OPEN since PRP-22) and a live Government run stay OPEN; all tests use a stubbed resolver.
- This ADR makes no FedRAMP, ATO or compliance claim.
