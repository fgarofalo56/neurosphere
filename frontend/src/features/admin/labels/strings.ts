import type { LabelState } from "./types";

/**
 * Words of the customer labels page and banner. Nothing here says data is classified correctly or
 * is compliant: a label layer reaches some assets, and the effective value is only as good as the
 * customer's labels and the values stewards declared.
 */
export const LABEL_END_OF_SUPPORT = "2027-11-12";

export const STATE_LABEL: Readonly<Record<LabelState, string>> = {
  connected: "Connected",
  partial: "Partly connected",
  not_connected: "Not connected",
};

export const SYSTEM_NAME: Readonly<Record<string, string>> = {
  purview: "Microsoft Purview",
  unity_catalog: "Databricks Unity Catalog",
  manual: "Manual labels",
};

export function systemName(system: string): string {
  return SYSTEM_NAME[system] ?? system;
}

const REASONS: Readonly<Record<string, string>> = {
  not_configured: "No connector is set up for this system.",
  not_built: "The connector for this system is not built yet.",
  disabled: "The connector is switched off.",
  awaiting_first_run: "The connector is configured and has not run yet.",
  idle: "The connector has nothing to read yet.",
  labels_not_supported_in_government:
    "Purview labels are not supported in Azure Government, so none are read.",
  labels_unavailable: "Mappings or connection state could not be read just now.",
  connector_runner_not_reporting: "The worker has not reported on this connector recently.",
  degraded: "The last run was incomplete.",
  failing: "The last run failed.",
  rate_limited: "The last run was rate limited.",
  stale: "The last run is older than expected.",
};

export function reasonText(reason: string | null): string | null {
  if (reason === null) return null;
  return REASONS[reason] ?? reason;
}

export const LIMITATION_TEXT: Readonly<Record<string, string>> = {
  retiring: `Microsoft is retiring Purview data governance; end of support is ${LABEL_END_OF_SUPPORT}.`,
  sensitivity_label_field_unverified:
    "Sensitivity labels are not read: the field that carries them is not verified. Classifications and lineage only.",
};

export const BANNER_STRINGS = {
  heading: "Customer labels",
  regionName: "Customer label coverage",
  loading: "Checking customer labels",
  unavailable: "Customer label status is not available right now.",
  caveat:
    "A value shown here is only as good as your labels and the values stewards declared. Assets with no label keep NeuroSphere's own value.",
  summary: (state: LabelState): string => {
    if (state === "connected") return "Customer labels are connected.";
    if (state === "partial") return "Customer labels are partly connected.";
    return "Customer labels are not connected. Sensitivity comes from NeuroSphere's own values.";
  },
  matched: (matched: number, scope: number): string => `${matched} of ${scope} assets labelled`,
  unmapped: (n: number): string => `${n} label${n === 1 ? "" : "s"} not mapped`,
  lastRead: (at: string): string => `Last read ${at}`,
  openPage: "Review customer labels",
} as const;

export const LABELS_STRINGS = {
  title: "Customer labels",
  description:
    "Map the labels your catalog uses to NeuroSphere sensitivity categories (a steward-set value always wins over a label).",
  noDomain: "Select a domain to see its customer labels.",
  statusTitle: "Label sources",
  statusTableLabel: "Status of each label source",
  unmappedTableLabel: "Unmapped label list",
  mappingTitle: "Label mapping",
  unmappedTitle: "Labels no mapping covers",
  unmappedNone: "Every label seen on this domain's assets is mapped.",
  unmappedHint:
    "Unmapped labels never change an effective value. Add one to the mapping to use it.",
  headers: {
    system: "Source",
    state: "State",
    assets: "Assets",
    read: "Last read",
    notes: "Notes",
  },
  noMapping: "No mapping for this source yet.",
  system: "Source",
  labelKind: "Kind",
  labelId: "Label",
  categories: "Sensitivity categories",
  classification: "Classification",
  classificationNone: "Leave unchanged",
  addEntry: "Add a label",
  removeEntry: "Remove",
  addFromUnmapped: "Add to mapping",
  review: "Review and save",
  reload: "Reload mapping",
  saved: "Mapping saved.",
  conflict: "This mapping changed since you loaded it. Reload it and review before saving again.",
  readOnly: "You can read this mapping. Saving needs the steward role on this domain.",
  truncated: "The scan stopped at its limit, so counts may be low.",
  loading: "Loading customer labels",
  needCategory: "Pick at least one category for every label.",
  needLabel: "Every row needs a label.",
  noEntries: "No labels in this mapping.",
} as const;

export const ENTITY_STRINGS = {
  sensitivity: "Sensitivity",
  stewardValue: "steward value",
  followsLabels:
    "Follows the customer labels through the label mapping (see Customer labels in the admin console)",
  notAssessed: "Not assessed",
  labels: "Customer labels",
  noLabels: "No customer labels read for this asset",
  overridden: "customer label, overridden by steward value",
  coverage: "Label coverage",
} as const;
