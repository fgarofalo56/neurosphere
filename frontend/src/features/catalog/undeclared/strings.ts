/**
 * Wording for the undeclared-agents page and the completeness tile. An "undeclared" agent is one
 * telemetry discovered that no one has registered: it is not called malicious, and nothing here
 * says the estate is complete, good or compliant.
 */
export const UNDECLARED_STRINGS = {
  title: "Undeclared agents",
  summary: "Agents that telemetry discovered and no one has registered yet.",
  description:
    "Agents that telemetry discovered and no one has registered yet. Registering one adds its owner, capabilities and data scopes to the catalog.",
  note: "Undeclared means unregistered, not unsafe. The list shows only agents telemetry has seen in the domains you can read, and may be partial.",
  loading: "Loading undeclared agents",
  failed: "The undeclared agents could not be loaded.",
  empty: "No undeclared agents were found in the scanned domains.",
  count: (n: number): string => `${String(n)} undeclared agent${n === 1 ? "" : "s"} listed`,
  truncated: (pages: number): string =>
    `Partial result: the scan stopped at its bound of ${String(pages)} pages (or the row limit), so more undeclared agents may exist.`,
  columns: {
    name: "Agent",
    domain: "Domain",
    rule: "Discovery rule",
    first: "First seen",
    last: "Last seen",
    action: "Action",
  },
  noRule: "(not recorded)",
  never: "(none recorded)",
  register: "Register",
  registerLabel: (name: string): string => `Register ${name}`,
  entityLoading: "Loading the draft agent",
  entityFailed: "The draft agent could not be loaded for editing.",
  registered: "Saved. The list was refreshed.",
} as const;

export const COMPLETENESS_STRINGS = {
  title: "Registration metadata completeness",
  loading: "Loading completeness",
  failed: "Completeness could not be loaded.",
  intro:
    "Share of registered (active) agents that carry an owner, a version label and capability tags. These numbers describe metadata that is present. They say nothing about quality or compliance.",
  noAgents: "not enough data",
  total: (n: number): string => `${String(n)} registered agent${n === 1 ? "" : "s"} scanned`,
  labels: {
    owner: "Owner",
    version_label: "Version label",
    capability_tags: "Capability tags",
    all_three: "All three",
  },
  count: (count: number, total: number): string => `${String(count)} of ${String(total)}`,
  unavailable: (reason: string): string => `Not available: ${reason}`,
  truncated: (pages: number): string =>
    `Partial result: the scan stopped at its bound of ${String(pages)} pages, so these counts cover only the agents scanned.`,
  reasons: {
    agent_capabilities_field_absent:
      "this deployment's agent contract has no capabilities field yet",
    agent_version_semver_field_absent:
      "this deployment's agent version contract has no semantic version field yet",
    owned_by_relation_unavailable: "owner relations cannot be read here",
  } as Readonly<Record<string, string>>,
  unknownReason: "the server did not provide a reason",
  openUndeclared: "Review undeclared agents",
} as const;
