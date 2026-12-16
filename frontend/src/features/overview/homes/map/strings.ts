import type { SourceKey, SourceState } from "../../../source-status/types";

/** Every visible string of the Map home, so tests assert exact values. */
export const MAP_HOME_STRINGS = {
  title: "Estate at a glance",
  summary: "Select an agent, model or tool to see its health, cost and links.",
  tableView: "Table view",
  loadingDomains: "Loading your domains...",
  pickDomain: "Choose a domain in the header domain switcher to see its estate.",
  noDomainSelected: "No domain selected",
  noDomainsNext: "Ask an administrator to give you access to a domain.",
  kpiRegion: "Key figures",
  spend: (days: number, kind: string | null) =>
    `Spend, ${days.toString()} days${kind === null ? "" : ` (${kind})`}`,
  waitingReview: "Waiting for review",
  waitingApproval: "Waiting for approval",
  waitingConfirmation: "Waiting for confirmation",
  connectBilling: "Connect cost and billing",
  stage: "Estate map",
  searchHeading: "Find on the map",
  layersLegend: "Map layers",
  layers: {
    all: "Everything",
    agent: "Agents",
    model: "Models",
    tool: "Tools",
    source: "Data sources",
  },
  legendHeading: "Legend",
  legendHealth: "Health",
  sourcesHeading: "Sources",
  sourcesManage: "Manage sources",
  spendHeading: "Daily spend",
  spendYesterday: "latest day",
  spendInvestigate: "Investigate cost",
  spendFailed: "Could not load spend",
  spendNoData: "No spend recorded for this window yet.",
  inspectorName: "Selected node",
  inspectorClose: "Close details",
  inspectorLoading: "Loading details...",
  inspectorFailed: "Could not load the details of this node.",
  connectedTo: "Connected to",
  andMore: (n: number) => `and ${n.toString()} more`,
  noData: "No data yet",
  expand: "Expand cluster",
  openFullPage: "Open full page",
  openInTable: "Open the table view",
  firstRun: {
    title: "Your map is empty",
    summary: "Connect Azure AI Foundry and NeuroSphere draws your agents, models and tools here.",
    connectFoundry: "Connect Azure AI Foundry",
    progress: (connected: number, total: number) =>
      `${connected.toString()} of ${total.toString()} sources connected`,
    stepsLabel: "Steps to a populated map",
    done: "Connected",
  },
} as const;

/** The first-run steps, in the order a new tenant connects sources. */
export const FIRST_RUN_STEPS: readonly {
  readonly source: SourceKey;
  readonly title: string;
  readonly effect: string;
}[] = [
  { source: "foundry", title: "Connect Foundry", effect: "Agents and models appear" },
  { source: "billing", title: "Add cost and billing", effect: "Every node gets a price" },
  { source: "apim_gateway", title: "Add gateways", effect: "Unregistered agents show up" },
  {
    source: "azure_monitor_telemetry",
    title: "Add Azure Monitor",
    effect: "Speed and error rates appear",
  },
];

export const SOURCE_STATE_WORDS: Readonly<Record<SourceState, string>> = {
  connected: "Connected",
  connected_no_data: "Connected, no data yet",
  failing: "Needs attention",
  not_connected: "Not connected",
};
