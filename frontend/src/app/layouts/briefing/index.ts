import { BriefingHome } from "../../../features/overview/homes/briefing/BriefingHome";
import type { LayoutModule } from "../contract";
import { BriefingShell } from "./BriefingShell";

/** The Briefing layout (PRP-142 item 5): top bar with five items, "All pages" sheet, written home. */
export const briefingLayoutModule: LayoutModule = {
  Shell: BriefingShell,
  Home: BriefingHome,
  ready: true,
};
