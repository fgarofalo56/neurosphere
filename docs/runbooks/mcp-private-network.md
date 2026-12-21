# Private-network MCP servers

Status date: 2026-12-21. This runbook covers PRP-69 and [ADR-0009](../adr/0009-mcp-private-network-servers.md): how an administrator lets one registered external MCP server reach an address inside the customer's private network, and the network step the product cannot do for you.

Verification status: verified in tests with a stubbed DNS resolver and an in-process MCP server. No live private network, real DNS answer or Government deployment has run it; those gates are OPEN.

## What the override does

By default the MCP client refuses any server whose host resolves to a private, loopback, link-local, CGNAT or metadata address. An override relaxes that for one server only:

| Rule | Value |
|---|---|
| Scope | One registered server id and its exact host. A different URL is a different registration with no override. |
| Ranges it may open | 1 to 8 CIDRs inside 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 or fc00::/7. IPv6 CIDRs must be /48 or narrower. |
| Never opened | 169.254.169.254, fd00:ec2::254, 168.63.129.16, loopback, link-local, CGNAT (100.64.0.0/10), multicast, documentation, reserved and NAT64 addresses, even inside a listed CIDR. |
| Hostname rules | Unchanged. Names ending in `.internal`, `.local`, `.home.arpa` or with a single label are still refused; register the server under a name outside those suffixes. |
| IP-literal URLs | Never carry an override. Register a DNS name so TLS checks the certificate against it. |
| When it is checked | At every connection, on the addresses the host resolves to then. Every address must be public or inside the server's CIDRs; otherwise the whole connection is refused with `ssrf_blocked_address`. The socket goes only to those vetted addresses. |
| Government | The approved host boundary still applies first. An override never reaches a host outside it or a Commercial host. |

## Turn it on

The feature is off unless the operator sets one API setting:

| Name | Default | Meaning |
|---|---|---|
| `NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED` | `false` | On: administrators may set overrides and stored ones are used. Off: setting is refused with `private_network_disabled`, stored overrides are ignored, and clearing still works. An unreadable value counts as off. |

Set it on the API workload (App Service app setting or the Helm API environment) and restart the API. For a local stack:

```bash
export NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED=true
```

The MCP server page then shows the switch as on for every server.

## Set or clear an override

Who: a deployment administrator, that is `config.manage` held on the customer's control domain (the same people who register MCP servers). `config.manage` in an ordinary domain is refused with `customer_scope_required`.

In the app: open MCP servers, open the server, and use the Private network panel. Enter the ranges, choose Review, check the exact host and ranges in the confirmation, then choose Set override. Remove override clears it after a confirmation.

Through the API (both need the server's current ETag in `If-Match`):

| Method | Path | Body |
|---|---|---|
| PUT | `/api/v1/mcp/admin/servers/{server_id}/private-network` | `{"host": "<the server's host>", "cidrs": ["10.20.0.0/16"]}` |
| DELETE | `/api/v1/mcp/admin/servers/{server_id}/private-network` | none |

Refusals you may see:

| Reason | Meaning |
|---|---|
| `private_network_disabled` | The switch is off. |
| `private_network_cidr_refused` | A CIDR is outside the four ranges or reaches a never-opened range. |
| `invalid_private_network_override` | Bad CIDR syntax, host bits set, a zone id, more than 8 CIDRs, a duplicate, an IPv6 prefix wider than /48, a host that is not the server's own, or a server registered by IP address. |
| `server_modified` | The ETag is stale; reload the server and try again. |
| `outside_government_boundary` / `cloud_boundary_mismatch` | The server is outside the Government boundary or registered for the other cloud. |

## Audit

Every set and clear writes a before and an after record to the `<customer>.mcp-admin` audit chain, refusals included. Operations: `mcp.server.private_network.set` and `mcp.server.private_network.clear`. The subject is the server id. The set records carry, in the outcome detail, the result code, the requested host and the number of CIDRs (for example `private_network_set:host=mcp.contoso.example:cidrs=2`), and in `target_version` a SHA-256 digest of the requested host and CIDR list. The audit store accepts only short machine codes in the detail, so the ranges themselves are on the server record (`set_by`, `set_at`) and in the server view. No URL path, resolved address or credential is recorded.

## The network step the product does not do

The override only changes what the MCP client's policy allows. Traffic still has to be able to leave the API and reach the server, and nothing in the product changes the network for you:

1. Egress allowlist. Add the server's private CIDR and port 443 (or the registered port) to the API workload's egress allowlist: the Helm `networkPolicy.egressAllowlist` value for Kubernetes, or an outbound NSG rule on the API subnet for App Service with VNet integration. Keep the entry as narrow as the override.
2. Routing. The API's network must route to that range (VNet peering, VPN or ExpressRoute).
3. DNS. The registered name must resolve, from the API, to the private address: a private DNS zone linked to the API's VNet, or a conditional forwarder.
4. Certificate. The server must present a certificate valid for the registered name, issued by a CA the API trusts.

Do not list the subnets that hold the deployment's own private endpoints (Cosmos DB, Key Vault, Event Hubs) in an override or in the allowlist entry for it. The application cannot tell those subnets apart today; a reserved-range check is a recorded follow-up.

## Turn it off

Set `NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED=false` (or remove it) and restart the API. Stored overrides stay on the server records but are ignored at once; private targets are refused again. Clear them through the panel or the DELETE route if they should not come back when the switch is turned on again.

Before reverting the PRP-69 code itself, clear every override first: a server record that still carries `private_network` fails validation on code that predates the field.

## Not covered

- Network changes (egress entries, NSG rules, private DNS zones, routing); they are the operator steps above.
- Relaxed hostname rules or IP-literal private URLs.
- A stored (UI) setting for the switch; it is an environment setting for now.
- Overrides for the MCP resource server, chart URLs or connectors.
