import type { ReactElement } from "react";
import { PlaceholderHome } from "../PlaceholderHome";

/** Placeholder created by PRP-142 item 1; item 4 owns this folder and builds the Console home. */
export function ConsoleHome(): ReactElement {
  return <PlaceholderHome layoutName="Console" />;
}
