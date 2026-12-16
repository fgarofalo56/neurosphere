import type { ReactElement } from "react";
import { PlaceholderHome } from "../PlaceholderHome";

/** Placeholder created by PRP-142 item 1; item 5 owns this folder and builds the Briefing home. */
export function BriefingHome(): ReactElement {
  return <PlaceholderHome layoutName="Briefing" />;
}
