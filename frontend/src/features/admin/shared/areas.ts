import {
  ADMIN_AUDIT_ROUTE,
  ADMIN_DOMAINS_ROUTE,
  ADMIN_IDENTITY_ROUTE,
  ADMIN_SYSTEM_ROUTE,
} from "./adminPaths";
import {
  ADMIN_CATALOG_IMPORT_ROUTE,
  ADMIN_CONNECTORS_ROUTE,
  ADMIN_COVERAGE_ROUTE,
  ADMIN_FEATURES_ROUTE,
  ADMIN_GATEWAYS_ROUTE,
  ADMIN_PRICING_ROUTE,
  ADMIN_PRODUCERS_ROUTE,
  ADMIN_REVIEW_POLICY_ROUTE,
} from "../sources/apiPaths";
import { ADMIN_CAPTURE_ROUTE } from "../capture/paths";
import { ADMIN_NOTIFICATIONS_ROUTE } from "../notifications/paths";
import { ADMIN_QUARANTINE_ROUTE } from "../quarantine/paths";

export interface AdminArea {
  readonly id: string;
  readonly label: string;
  readonly to: string;
  readonly description: string;
  /** Permission the area's primary API call needs (nav hint only; the API decides each request). */
  readonly permission: string;
}

/**
 * The admin console areas. `AdminTabs` and the console landing render this list. PRP-57 may only
 * append entries.
 */
export const ADMIN_AREAS: readonly AdminArea[] = [
  {
    id: "identity",
    label: "Identity",
    to: `/${ADMIN_IDENTITY_ROUTE}`,
    description: "Users, roles, domain scopes, grants and revocation.",
    permission: "policy.manage",
  },
  {
    id: "domains",
    label: "Domains",
    to: `/${ADMIN_DOMAINS_ROUTE}`,
    description: "The domain registry: create and retire domains.",
    permission: "config.manage",
  },
  {
    id: "system",
    label: "System",
    to: `/${ADMIN_SYSTEM_ROUTE}`,
    description: "Component status, first-run checklist and stored settings.",
    permission: "config.manage",
  },
  {
    id: "audit",
    label: "Audit search",
    to: `/${ADMIN_AUDIT_ROUTE}`,
    description: "Search, denials, SIEM sink status and export.",
    permission: "audit.read",
  },
  // PRP-57: data sources, pricing and feature settings.
  {
    id: "producers",
    label: "Producers",
    to: `/${ADMIN_PRODUCERS_ROUTE}`,
    description: "Ingest producers: create, rotate the secret once, disable.",
    permission: "config.manage",
  },
  {
    id: "connectors",
    label: "Connectors",
    to: `/${ADMIN_CONNECTORS_ROUTE}`,
    description: "Connector configurations with credential references.",
    permission: "config.manage",
  },
  {
    id: "gateways",
    label: "Gateways",
    to: `/${ADMIN_GATEWAYS_ROUTE}`,
    description: "Register an API Management gateway.",
    permission: "config.manage",
  },
  {
    id: "catalog-import",
    label: "Catalog import",
    to: `/${ADMIN_CATALOG_IMPORT_ROUTE}`,
    description: "Import catalog entities, dry run first.",
    permission: "config.manage",
  },
  {
    id: "pricing",
    label: "Pricing",
    to: `/${ADMIN_PRICING_ROUTE}`,
    description: "Price sheets and budgets.",
    permission: "config.manage",
  },
  {
    id: "features",
    label: "Features",
    to: `/${ADMIN_FEATURES_ROUTE}`,
    description: "Models and feature settings.",
    permission: "config.manage",
  },
  {
    id: "review-policy",
    label: "Review policy",
    to: `/${ADMIN_REVIEW_POLICY_ROUTE}`,
    description: "Approval rules, SLAs and escalation for human review.",
    permission: "config.manage",
  },
  // PRP-103 item 5: read-only interaction capture policies and status.
  {
    id: "capture",
    label: "Interaction capture",
    to: `/${ADMIN_CAPTURE_ROUTE}`,
    description: "Capture policies, capture status, off reasons and counters (read-only).",
    permission: "config.manage",
  },
  // PRP-107 item 7: notification channels, subscriptions and deliveries.
  {
    id: "notifications",
    label: "Notifications",
    to: `/${ADMIN_NOTIFICATIONS_ROUTE}`,
    description: "Channels, subscriptions and delivery status for governance alerts.",
    permission: "config.manage",
  },
  // PRP-79 item 4: read-only quarantine records; replay stays the operator CLI.
  {
    id: "quarantine",
    label: "Quarantine",
    to: `/${ADMIN_QUARANTINE_ROUTE}`,
    description:
      "Events the pipeline set aside, with the reason and the replay command (read-only).",
    permission: "config.manage",
  },
  // PRP-117 item 6: read-only estate connector coverage and freshness.
  {
    id: "coverage",
    label: "Coverage",
    to: `/${ADMIN_COVERAGE_ROUTE}`,
    description: "What each connector covers, how fresh it is and why it is not reporting.",
    permission: "config.manage",
  },
];
