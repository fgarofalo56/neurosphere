/** User-facing text of the who-could panel (PRP-119). No claim of safety or compliance. */
export const COULD_STRINGS = {
  title: "Who could use this data",
  note: "Entitlements NeuroSphere collected for the identities that agents, tools and services run as. This is not a list of everyone with access.",
  run: "Run",
  running: "Running",
  presets: {
    label: "Question",
    writePii: "Who could write personal data (PII)",
    readRestricted: "Who could read restricted data",
  },
  accessLabel: "At least",
  access: { read: "Read", write: "Write", admin: "Admin" },
  planeLabel: "Plane",
  plane: { any: "Any", control: "Control plane", data: "Data plane" },
  categoryLabel: "Sensitivity category",
  anyCategory: "Any category",
  table: {
    label: "Collected entitlements",
    subject: "Agent, tool or service",
    identity: "Runs as",
    grant: "Entitlement",
    access: "Access",
    plane: "Plane",
    asset: "Data asset",
    did: "Used in window",
    evidence: "Evidence",
    lastObserved: "Last observed",
    didYes: "Observed",
    didNo: "Not observed",
    didUnknown: "Unknown",
  },
  empty: "No collected entitlement matches. This does not mean no one has access.",
  summary: (rows: number, assets: number): string =>
    `${String(rows)} ${rows === 1 ? "entitlement" : "entitlements"} across ${String(assets)} ${assets === 1 ? "asset" : "assets"}`,
  coverage: {
    title: "Collection coverage",
    partial: "Partial: this answer only covers identities whose entitlements were collected.",
    notCollected:
      "Nothing collected: no identity in scope has collected entitlements, so no rows are shown. This is not the same as no one having access.",
    identities: (state: string, n: number): string => `${state.replace(/_/g, " ")}: ${String(n)}`,
    withoutIdentity: (n: number): string =>
      `${String(n)} ${n === 1 ? "subject has" : "subjects have"} no run-as identity on record.`,
    planes: (planes: readonly string[]): string =>
      planes.length === 0 ? "No planes collected." : `Planes collected: ${planes.join(", ")}.`,
    fresh: (oldest: string | null, newest: string | null): string =>
      oldest === null || newest === null
        ? "Collection time unknown."
        : `Collected between ${oldest} and ${newest}.`,
  },
  partialTitle: "Partial result",
  partial: (reason: string, scanned: number): string =>
    `This result is partial: ${reason}. ${String(scanned)} assets were scanned. Rows that were not reached are missing.`,
  reasons: {
    max_assets: "the scan reached its asset limit",
    max_rows: "the result reached its row limit",
    max_edges: "the walk reached its relationship limit",
    timeout_ms: "the scan reached its time limit",
  } as Readonly<Record<string, string>>,
  reasonUnknown: "a bound stopped the scan",
  errors: {
    title: "Could not run the question",
    generic: "The request failed. Try again.",
  },
} as const;
