import type { NavIconName } from "../../../design-system";
import type { NavGroup } from "../../navigation";

/**
 * One icon per navigation group, for the Console rail and the Map task rail. The glyphs are the
 * design-system's inline SVGs (`NavIcon`, PRP-142 item 2; placeholders until it lands). The group
 * name is always the accessible name of the control; the icon is decorative.
 */
export const NAV_GROUP_ICONS: Readonly<Record<NavGroup, NavIconName>> = {
  Overview: "overview",
  "Cost & usage": "cost",
  Agents: "agents",
  Quality: "quality",
  "Review & curation": "review",
  Governance: "governance",
  Reports: "reports",
  Platform: "platform",
  Admin: "admin",
};

/** Icon of a section; ungrouped entries use the "pages" glyph. */
export function navGroupIcon(group: NavGroup | undefined): NavIconName {
  return group === undefined ? "pages" : NAV_GROUP_ICONS[group];
}
