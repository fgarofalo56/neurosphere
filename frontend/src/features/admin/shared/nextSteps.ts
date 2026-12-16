import {
  ADMIN_CONNECTORS_ROUTE,
  ADMIN_COVERAGE_ROUTE,
  ADMIN_FEATURES_ROUTE,
} from "../sources/apiPaths";
import { ADMIN_NOTIFICATIONS_ROUTE } from "../notifications/paths";
import {
  ADMIN_DOMAINS_ROUTE,
  ADMIN_HOME_PATH,
  ADMIN_IDENTITY_ROUTE,
  ADMIN_SYSTEM_ROUTE,
} from "./adminPaths";

/** The next step an empty admin state points at: the words of the link and the route it opens. */
export interface AdminNextStep {
  readonly label: string;
  readonly to: string;
}

/** One place for the next steps the admin empty states share, so tests assert exact targets. */
export const ADMIN_NEXT = {
  home: { label: "Back to the admin overview", to: ADMIN_HOME_PATH },
  system: { label: "Check the system status", to: `/${ADMIN_SYSTEM_ROUTE}` },
  identity: { label: "Open people and access", to: `/${ADMIN_IDENTITY_ROUTE}` },
  domains: { label: "Open domains", to: `/${ADMIN_DOMAINS_ROUTE}` },
  connectors: { label: "Connect a source", to: `/${ADMIN_CONNECTORS_ROUTE}` },
  coverage: { label: "See what each source covers", to: `/${ADMIN_COVERAGE_ROUTE}` },
  features: { label: "Open models and feature settings", to: `/${ADMIN_FEATURES_ROUTE}` },
  notifications: { label: "Open notifications", to: `/${ADMIN_NOTIFICATIONS_ROUTE}` },
} as const satisfies Record<string, AdminNextStep>;
