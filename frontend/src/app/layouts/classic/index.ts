import { OverviewPage } from "../../../features/overview/OverviewPage";
import type { LayoutModule } from "../contract";
import { ClassicShell } from "./ClassicShell";

/** Today's shell and home, unchanged. Removed by PRP-142 item 12. */
export const classicLayoutModule: LayoutModule = {
  Shell: ClassicShell,
  Home: OverviewPage,
  ready: true,
};
