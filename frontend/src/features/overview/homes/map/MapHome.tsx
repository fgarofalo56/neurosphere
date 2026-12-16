import type { ReactElement } from "react";
import { PlaceholderHome } from "../PlaceholderHome";

/**
 * Placeholder created by PRP-142 item 1; item 6 owns this folder and builds the Map home on the
 * lazily loaded `EstateMap`. Reached only through the Map layout module's dynamic import.
 */
export function MapHome(): ReactElement {
  return <PlaceholderHome layoutName="Map" />;
}
