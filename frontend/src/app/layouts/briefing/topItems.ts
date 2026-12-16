import { ADMIN_CONNECTORS_ROUTE } from "../../../features/admin/sources/apiPaths";
import { CATALOG_EXPLORER_ROUTE } from "../../../features/catalog/paths";
import { GOVPOLICY_POLICIES_ROUTE } from "../../../features/governance/policy/paths";
import { MAP_PATH } from "../../../features/map/paths";
import { OVERVIEW_PATH } from "../../../features/overview/paths";
import { withDomain, type NavItem } from "../../navigation";

/**
 * The five top navigation items of the Briefing layout. The first four resolve their target from
 * the shell model's visible entries, so an entry the caller may not see is not offered (the model
 * is `isNavItemVisible` already applied; nothing here filters again). The fifth, "All pages", is
 * the sheet trigger and is not a link.
 */

export interface BriefingTopItem {
  readonly key: "briefing" | "map" | "agents" | "sources";
  readonly label: string;
  /** Path of the model entry the item opens (without the domain query). */
  readonly to: string;
  /** `to` carrying `?domain_id=`, for the link. */
  readonly href: string;
}

interface TopSpec {
  readonly key: BriefingTopItem["key"];
  readonly label: string;
  /** Candidate targets in order; the first one the model lists wins. */
  readonly targets: readonly string[];
}

export const BRIEFING_TOP_SPECS: readonly TopSpec[] = [
  { key: "briefing", label: "Briefing", targets: [OVERVIEW_PATH] },
  { key: "map", label: "Estate map", targets: [MAP_PATH] },
  {
    key: "agents",
    label: "Agents and policies",
    targets: [`/${CATALOG_EXPLORER_ROUTE}`, `/${GOVPOLICY_POLICIES_ROUTE}`],
  },
  { key: "sources", label: "Sources", targets: [`/${ADMIN_CONNECTORS_ROUTE}`] },
];

export const ALL_PAGES_LABEL = "All pages";

/** The top items the model allows, in order; an item whose target entries are all hidden is dropped. */
export function resolveTopItems(
  items: readonly NavItem[],
  domainId: string,
): readonly BriefingTopItem[] {
  const resolved: BriefingTopItem[] = [];
  for (const spec of BRIEFING_TOP_SPECS) {
    const target = spec.targets.find((to) => items.some((item) => item.to === to));
    if (target === undefined) continue;
    resolved.push({
      key: spec.key,
      label: spec.label,
      to: target,
      href: withDomain(target, domainId),
    });
  }
  return resolved;
}
