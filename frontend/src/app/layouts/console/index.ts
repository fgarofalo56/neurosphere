import { ConsoleHome } from "../../../features/overview/homes/console/ConsoleHome";
import type { LayoutModule } from "../contract";
import { PlaceholderShell } from "../shared/PlaceholderShell";

/**
 * Placeholder created by PRP-142 item 1. Item 4 owns this folder: it replaces the shell and sets
 * `ready: true` once the Console layout is complete.
 */
export const consoleLayoutModule: LayoutModule = {
  Shell: PlaceholderShell,
  Home: ConsoleHome,
  ready: false,
};
