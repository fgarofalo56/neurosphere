import { CONNECTORS_HREF, SOURCE_LABELS } from "../../../source-status/strings";
import { SOURCE_KEYS } from "../../../source-status/types";
import type { SourceKey, SourceState, SourceStatusEntry } from "../../../source-status/types";
import type { Series } from "../../../dashboards/types";

/** Pure helpers of the Console home (no requests), kept apart so tests can pin them. */

/** Sources that count as connected (data may not have arrived yet). */
export function isConnected(state: SourceState): boolean {
  return state === "connected" || state === "connected_no_data";
}

export function connectedCount(sources: readonly SourceStatusEntry[]): number {
  return sources.filter((s) => isConnected(s.state)).length;
}

/** First-run: the status is known and at most one source is connected (instead of empty charts). */
export function isFirstRun(sources: readonly SourceStatusEntry[] | undefined): boolean {
  return sources !== undefined && connectedCount(sources) <= 1;
}

export function progressText(sources: readonly SourceStatusEntry[]): string {
  return `${connectedCount(sources).toString()} of ${SOURCE_KEYS.length.toString()} sources connected`;
}

export const SOURCE_STATE_WORDS: Readonly<Record<SourceState, string>> = {
  connected: "Connected",
  connected_no_data: "Connected, no data yet",
  failing: "Needs attention",
  not_connected: "Not connected",
};

export interface FirstRunStep {
  readonly number: number;
  readonly title: string;
  readonly detail: string;
  /** done: the source is connected; active: do this next; later: waits on an earlier step. */
  readonly status: "done" | "active" | "later" | "optional";
  readonly action?: { readonly label: string; readonly to: string };
}

function stateOf(sources: readonly SourceStatusEntry[], key: SourceKey): SourceState {
  return sources.find((s) => s.source === key)?.state ?? "not_connected";
}

/**
 * The four numbered steps of the first-run state. Steps 1 and 2 are the sources a first estate
 * needs, 3 and 4 are optional. Every step that has an action links to an existing page.
 */
export function firstRunSteps(sources: readonly SourceStatusEntry[]): FirstRunStep[] {
  const foundry = isConnected(stateOf(sources, "foundry"));
  const billing = isConnected(stateOf(sources, "billing"));
  const gateways =
    isConnected(stateOf(sources, "apim_gateway")) ||
    isConnected(stateOf(sources, "azure_monitor_telemetry"));
  return [
    {
      number: 1,
      title: `Connect ${SOURCE_LABELS.foundry}`,
      detail: "Finds agents, model deployments and evaluations.",
      status: foundry ? "done" : "active",
      action: { label: "Connect Foundry", to: CONNECTORS_HREF },
    },
    {
      number: 2,
      title: "Add cost and billing",
      detail: "Puts a daily price on every agent and model.",
      status: billing ? "done" : foundry ? "active" : "later",
      action: { label: "Add billing", to: CONNECTORS_HREF },
    },
    {
      number: 3,
      title: "Add API Management and Azure Monitor",
      detail: "Traffic, latency and agents nobody registered.",
      status: gateways ? "done" : "optional",
      action: { label: "Add gateways", to: CONNECTORS_HREF },
    },
    {
      number: 4,
      title: "Invite domain owners",
      detail: "So every agent has someone accountable.",
      status: "optional",
      action: { label: "Open identity", to: "/admin/identity" },
    },
  ];
}

/** Daily values of a series; an unknown point stays null (the sparkline breaks, never 0). */
export function seriesValues(series: Series): (number | null)[] {
  return series.points.map((p) =>
    p.value.status === "known" && p.value.value !== null ? p.value.value : null,
  );
}

export interface SpendChange {
  readonly recent: number;
  readonly previous: number;
  /** Whole percent, signed; null when the earlier window was zero. */
  readonly percent: number | null;
}

const WINDOW_DAYS = 3;

/**
 * Last three days against the three before, per series. Needs six KNOWN daily points, otherwise
 * null: a change is never computed over gaps or invented.
 */
export function spendChange(series: Series): SpendChange | null {
  const values = seriesValues(series);
  if (values.length < WINDOW_DAYS * 2) return null;
  const tail = values.slice(-WINDOW_DAYS * 2);
  if (tail.some((v) => v === null)) return null;
  const nums = tail as number[];
  const previous = nums.slice(0, WINDOW_DAYS).reduce((a, b) => a + b, 0);
  const recent = nums.slice(WINDOW_DAYS).reduce((a, b) => a + b, 0);
  const percent = previous === 0 ? null : Math.round(((recent - previous) / previous) * 100);
  return { recent, previous, percent };
}

/** "+12%", "-4%", "0%"; a change from nothing has no percentage. */
export function percentText(percent: number | null): string {
  if (percent === null) return "new spend";
  if (percent === 0) return "0%";
  return `${percent > 0 ? "+" : "-"}${Math.abs(percent).toString()}%`;
}

/** Label of a currency series, product words only. */
export function seriesLabel(series: Series): string {
  const parts: string[] = [];
  if (series.currency !== null) parts.push(series.currency);
  if (series.kind !== null) parts.push(series.kind);
  return parts.length === 0 ? series.label : parts.join(", ");
}
