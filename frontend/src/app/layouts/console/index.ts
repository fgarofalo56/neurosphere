import { ConsoleHome } from "../../../features/overview/homes/console/ConsoleHome";
import type { LayoutModule } from "../contract";
import { ConsoleShell } from "./ConsoleShell";

/** The Console layout (PRP-142 item 4): icon rail, page list of the current area, Ctrl K palette. */
export const consoleLayoutModule: LayoutModule = {
  Shell: ConsoleShell,
  Home: ConsoleHome,
  ready: true,
};
