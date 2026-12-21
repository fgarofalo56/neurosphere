# DFD: server-side request forgery (SSRF)

Abuse case AC-3 in [`../threat-model.md`](../threat-model.md#ac-3-server-side-request-forgery).
Boundaries touched: B5, B6, B8 and the additional boundaries A4 (MCP) and A5 (deployment).

SSRF makes a NeuroSphere server fetch a URL the attacker chose, so the request carries the
server's network position and identity. High-value targets inside an Azure deployment are the
instance metadata service (169.254.169.254, which can mint managed-identity tokens), the platform
address 168.63.129.16, private endpoints (Cosmos, Key Vault, Event Hubs) and, for a Government
deployment, any Commercial endpoint. URL sources an attacker can influence:

- a chart plan from the copilot carrying external `url` data;
- a URL suggested by the model or planted in retrieved content;
- an administrator-registered external MCP server, or a redirect from it;
- connector manifest endpoints and deployment-scan hosts.

```mermaid
flowchart LR
  subgraph Untrusted["Untrusted URL sources"]
    CP["Chart plan url data"]
    MU["Model or retrieved-content URL"]
    MR["External MCP server URL or redirect"]
    CM["Connector manifest endpoint"]
  end
  subgraph App["NeuroSphere workloads"]
    CVAL{{"S1 chart validator rejects external url data"}}
    NOURL{{"S2 tools take no URL parameter; hosts come from CloudProfile"}}
    REGX{{"S3 exact HTTPS registration, admin approval, no wildcard"}}
    RES{{"S4 resolve DNS, block private, loopback, link-local, CGNAT and metadata; recheck every redirect hop"}}
    MAN{{"S5 manifest validation: vault host must match a supported cloud"}}
    FETCH["Outbound HTTP client"]
  end
  subgraph Net["Network boundary"]
    NP{{"S6 default-deny egress: NetworkPolicy and NSG allowlist"}}
    GOV{{"S7 Government egress allowlist: no Commercial host"}}
  end
  subgraph Internal["Sensitive internal targets"]
    IMDS["Instance metadata 169.254.169.254"]
    WIRE["Platform address 168.63.129.16"]
    PE[("Private endpoints: Cosmos, Key Vault, Event Hubs")]
  end
  subgraph Outside["External targets"]
    OK["Approved endpoint"]
    EVIL["Attacker host or Commercial host from Government"]
  end

  CP --> CVAL
  MU --> NOURL
  MR --> REGX
  REGX --> RES
  CM --> MAN
  RES --> FETCH
  MAN --> FETCH
  NOURL --> FETCH
  FETCH --> NP
  NP --> GOV
  GOV -- "allowlisted only" --> OK

  CVAL -. "blocked: fetch from browser or server" .-> EVIL
  RES -. "blocked: rebinding to metadata" .-> IMDS
  RES -. "blocked" .-> WIRE
  NP -. "blocked: lateral call" .-> PE
  GOV -. "blocked: cross-cloud egress" .-> EVIL

  classDef control fill:#e8f4ea,stroke:#2e7d32,color:#1b3a1e
  classDef attacker fill:#fdecea,stroke:#c62828,color:#5b1210
  class CVAL,NOURL,REGX,RES,MAN,NP,GOV control
  class CP,MU,MR,CM,EVIL attacker
```

## Where each control sits

| Control | Boundary | Mechanism | Owner | State |
|---|---|---|---|---|
| S1 | B2, B6 | Vega-Lite subset: no `expr`, signals or external `url` data; `vega-interpreter` in a sandboxed iframe | PRP-19 | Planned |
| S2 | B5, B6, A5 | Hosts are frozen per-cloud facts in `packages/core/neurosphere_core/cloud/profile.py`; the resource scan builds its management host from the `CloudProfile` and sends a fixed query (`services/api/neurosphere_api/deploy/scan/graph.py`) | PRP-05, PRP-08 | In repo |
| S3, S4 | A4 | MCP client: explicit administrator registration of exact HTTPS URLs; block after DNS resolution (loopback, link-local including metadata, RFC 1918, unique local, CGNAT, 168.63.129.16, metadata hostnames); redirects are never followed (the guarded transport refuses any request off the exact URL); one per-server private-network override (below) | PRP-22, PRP-69 | In repo |
| S5 | B8 | `connectors/sdk-python/neurosphere_connector/manifest.py` cross-field rule: vault host matches a supported cloud | PRP-09 | In repo |
| S6 | All egress | Helm NetworkPolicy default-deny egress with allowlist values; Bicep NSG and private endpoints (PRP-12 item 3) | PRP-12 | In progress |
| S7 | All egress (Government) | Government egress allowlist and no-Commercial-egress test | PRP-20 | Planned |

### S4 private-network override (ADR-0009)

S4 has one exception, decided in [ADR-0009](../../adr/0009-mcp-private-network-servers.md). With the deployment switch `NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED` on (default off), a deployment administrator holding `config.manage` at deployment scope may give one registered server an override: its exact host plus 1 to 8 CIDRs inside 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 or fc00::/7. Its limits:

- Address checks only. Hostname rules (`.internal`, `.local`, single-label names) and the refusal of IP-literal URLs are unchanged.
- Bound to one server id and its exact host. The URL is immutable, so a different URL is a new registration without an override.
- Judged at every connection on the addresses actually resolved and then pinned: each must be public, or inside the server's CIDRs and not never-overridable. A mix with any other address refuses the whole target (`ssrf_blocked_address`).
- Never opens metadata (169.254.169.254, fd00:ec2::254), 168.63.129.16, loopback, link-local, CGNAT, multicast, documentation, reserved or NAT64 addresses. A CIDR that reaches them is refused when it is set.
- Government: `check_boundary` still runs first; the override never reaches outside the approved suffixes or a Commercial host.
- Set and clear are separate audited operations (`mcp.server.private_network.set` / `.clear`), refusals included, with `If-Match`.
- Residual risk: the application does not know its own private-endpoint subnets, so a listed CIDR could cover them. S6 (egress allowlist, operator step in `docs/runbooks/mcp-private-network.md`) is the control; a reserved-CIDR list is a follow-up.

## Tests

- SSRF URL cases in the shared corpus: `tests/security/injection/` (PRP-12 item 4).
- MCP SSRF unit suite: `packages/core/tests/mcp_core/test_mcp_ssrf.py` (PRP-22, in repo).
- Private-network override: `packages/core/tests/mcp_core/test_mcp_private_network.py`, `services/api/tests/mcp_api/test_client_private_network.py`, `services/api/tests/mcp_api/test_admin_private_network.py` and `tests/security/mcp/test_private_network_override.py` (PRP-69, in repo; stubbed DNS only).
- Government no-Commercial-egress suite: `tests/security/egress/` (planned, owner PRP-20).
- Default-deny egress render test: `tests/security/network/test_networkpolicy_render.py` (PRP-12 item 3).
