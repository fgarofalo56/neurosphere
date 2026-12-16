import type { RouteObject } from "react-router";
import { HomeSwitch } from "./homes/HomeSwitch";

/** The home route (index of the shell layout): the active layout's home (PRP-142). */
export const overviewRoutes: RouteObject[] = [{ index: true, element: <HomeSwitch /> }];
