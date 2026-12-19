/**
 * User-visible text of the run-as field and identity panel (PRP-118). Entitlements are what an
 * identity COULD access. "Not collected" means NeuroSphere does not know, never "no access".
 */
export const IDENTITY_STRINGS = {
  field: {
    legend: "Runs as (optional)",
    hint: "The workload identity this runs as. Give a client id, an Azure resource id, or both. Leave both empty to skip.",
    kind: "Identity kind",
    clientId: "Client id",
    clientIdHint: "Application (client) id, a GUID.",
    resourceId: "Azure resource id",
    resourceIdHint: "Starts with /subscriptions/.",
    badClientId: "Enter a GUID such as 00000000-0000-4000-8000-000000000000.",
    badResourceId: "Enter an Azure resource id that starts with /subscriptions/.",
    kinds: {
      managed_identity_user: "User-assigned managed identity",
      managed_identity_system: "System-assigned managed identity",
      service_principal: "Service principal",
      app_registration: "App registration",
      entra_agent_id: "Entra agent identity",
      other: "Other",
    } as Record<string, string>,
  },
  panel: {
    title: "Run-as identities",
    loading: "Loading run-as identities",
    failed: "Could not load run-as identities.",
    none: "No run-as identity is declared.",
    declare: "Declare run-as identity",
    declareSubmit: "Save run-as identity",
    declaring: "Saving",
    declared: "Run-as identity saved.",
    declareFailed: (reason: string): string => `The run-as identity was not saved (${reason}).`,
    cancel: "Cancel",
    discovery: { declared: "declared", discovered: "discovered" } as Record<string, string>,
    clientId: "Client id",
    resourceId: "Resource id",
    planes: "Planes read",
    collectedAt: "Collected",
    unmatched: (n: number): string =>
      n === 1
        ? "1 grant points at something that is not in the catalog."
        : `${String(n)} grants point at things that are not in the catalog.`,
    truncated: "Only the first entitlements are shown.",
    noEntitlements: "No entitlement was observed for this identity.",
    columns: {
      target: "Target",
      role: "Role or permission",
      plane: "Plane",
      access: "Access",
      source: "Source",
      lastObserved: "Last observed",
      ended: "Ended",
    },
    unmapped: "unmapped role, shown as admin",
    states: {
      collected: "collected",
      partial: "partial",
      not_collected: "not collected",
      failed: "collection failed",
    } as Record<string, string>,
    stateText: {
      collected: "Entitlements were collected for every surface that is turned on.",
      partial:
        "Partial: some entitlements were read, some were not. What is shown is incomplete, not the full list.",
      not_collected:
        "Not collected: NeuroSphere does not know what this identity can access. This is not the same as no access.",
      failed:
        "Collection failed: NeuroSphere does not know what this identity can access. This is not the same as no access.",
    } as Record<string, string>,
    reason: (code: string): string => `Reason: ${code}`,
  },
} as const;
