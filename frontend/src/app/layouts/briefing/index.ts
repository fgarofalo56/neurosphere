import { BriefingHome } from "../../../features/overview/homes/briefing/BriefingHome";
import type { LayoutModule } from "../contract";
import { PlaceholderShell } from "../shared/PlaceholderShell";

/**
 * Placeholder created by PRP-142 item 1. Item 5 owns this folder: it replaces the shell and sets
 * `ready: true` once the Briefing layout is complete.
 */
export const briefingLayoutModule: LayoutModule = {
  Shell: PlaceholderShell,
  Home: BriefingHome,
  ready: false,
};
