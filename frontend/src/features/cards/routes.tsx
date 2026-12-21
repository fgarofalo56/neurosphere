import type { RouteObject } from "react-router";
import type { NavItem } from "../../app/routes";
import { CardPage } from "./CardPage";
import { CARDS_ROUTE } from "./paths";
import { STRINGS } from "./strings";

export const cardsRoutes: RouteObject[] = [{ path: CARDS_ROUTE, element: <CardPage /> }];

/** Navigation is a usability aid only; the API decides access on every request. */
export function cardsNavItems(): NavItem[] {
  return [{ to: `/${CARDS_ROUTE}`, label: STRINGS.navLabel, permission: "data.read" }];
}
