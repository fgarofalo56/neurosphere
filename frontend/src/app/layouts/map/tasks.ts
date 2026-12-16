import type { NavIconName } from "../../../design-system";
import { COST_DASHBOARD_PATH } from "../../../features/dashboards/paths";
import { OVERVIEW_PATH } from "../../../features/overview/paths";
import { REVIEW_PATH } from "../../../features/review/paths";
import { CONNECTORS_HREF } from "../../../features/source-status/strings";
import type { NavItem } from "../../navigation";

/**
 * The tasks of the Map layout's rail (PRP-142, mockup C). A task is something a person wants to
 * do, not a page: each one links to the existing page that does the work. The target is looked up
 * in the navigation model (`ShellModel.items`, already filtered by `isNavItemVisible`), so a task
 * whose page the caller may not see is hidden, exactly as the page would be in any other layout.
 */

export type MapTaskKey = "estate" | "find" | "review" | "cost" | "sources";

export interface MapTask {
  readonly key: MapTaskKey;
  readonly label: string;
  readonly description: string;
  readonly icon: NavIconName;
  /** Candidate pages in order of preference; the first one the model lists wins. */
  readonly candidates: readonly string[];
}

export const FIND_AGENT_PATH = "/recommendations/find";
export const VIOLATIONS_PATH = "/governance/violations";

export const MAP_TASKS: readonly MapTask[] = [
  {
    key: "estate",
    label: "Estate at a glance",
    description: "Health, cost and what changed",
    icon: "map",
    candidates: [OVERVIEW_PATH],
  },
  {
    key: "find",
    label: "Find an agent",
    description: "Search by job, owner or model",
    icon: "search",
    candidates: [FIND_AGENT_PATH],
  },
  {
    key: "review",
    label: "Review changes",
    description: "Violations and approvals",
    icon: "review",
    candidates: [REVIEW_PATH, VIOLATIONS_PATH],
  },
  {
    key: "cost",
    label: "Investigate cost",
    description: "Spend by agent and domain",
    icon: "cost",
    candidates: [COST_DASHBOARD_PATH],
  },
  {
    key: "sources",
    label: "Connect sources",
    description: "Where the map gets its data",
    icon: "platform",
    candidates: [CONNECTORS_HREF],
  },
];

export interface ResolvedTask {
  readonly task: MapTask;
  /** The navigation entry the task opens; its `to` carries no query string. */
  readonly item: NavItem;
}

function pathOf(to: string): string {
  return to.split("?")[0] ?? to;
}

/** Tasks whose page is in `items` (the model's visible entries), in task order. */
export function resolveTasks(items: readonly NavItem[]): ResolvedTask[] {
  const resolved: ResolvedTask[] = [];
  for (const task of MAP_TASKS) {
    for (const candidate of task.candidates) {
      const item = items.find((entry) => pathOf(entry.to) === candidate);
      if (item !== undefined) {
        resolved.push({ task, item });
        break;
      }
    }
  }
  return resolved;
}

/** True when `pathname` is the task's page (or below it); the home matches only "/". */
export function isTaskCurrent(item: NavItem, pathname: string): boolean {
  const base = pathOf(item.to);
  return pathname === base || (base !== "/" && pathname.startsWith(`${base}/`));
}
