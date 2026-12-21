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
import { ADMIN_LABELS_ROUTE } from "../labels/paths";
import { ADMIN_LIFECYCLE_ROUTE } from "../lifecycle/paths";
import { ADMIN_NOTIFICATIONS_ROUTE } from "../notifications/paths";
import { ADMIN_QUARANTINE_ROUTE } from "../quarantine/paths";

export type AdminAreaGroup = "access" | "sources" | "money" | "oversight" | "health";

/** Sections of the admin landing page, in order, with their heading in product words. */
export const ADMIN_AREA_GROUPS: readonly { readonly id: AdminAreaGroup; readonly label: string }[] =
  [
    { id: "health", label: "Is everything working?" },
    { id: "sources", label: "Bring data in" },
    { id: "access", label: "People and access" },
    { id: "money", label: "Cost and models" },
    { id: "oversight", label: "Review and alerts" },
  ];

export interface AdminArea {
  readonly id: string;
  readonly label: string;
  readonly to: string;
  readonly description: string;
  /** The landing-page section that lists the area (product words, no component names). */
  readonly group: AdminAreaGroup;
  /** Permission the area's primary API call needs (nav hint only; the API decides each request). */
  readonly permission: string;
}

/**
 * The admin console areas. The admin landing page renders this list as grouped sections. PRP-57 may only
 * append entries.
 */
export const ADMIN_AREAS: readonly AdminArea[] = [
  {
    id: "identity",
    label: "Identity",
    to: `/${ADMIN_IDENTITY_ROUTE}`,
    description: "Users, roles, domain scopes, grants and revocation.",
    group: "access",
    permission: "policy.manage",
  },
  {
    id: "domains",
    label: "Domains",
    to: `/${ADMIN_DOMAINS_ROUTE}`,
    description: "The domain registry: create and retire domains.",
    group: "access",
    permission: "config.manage",
  },
  {
    id: "system",
    label: "System",
    to: `/${ADMIN_SYSTEM_ROUTE}`,
    description: "Component status, first-run checklist and stored settings.",
    group: "health",
    permission: "config.manage",
  },
  {
    id: "audit",
    label: "Audit search",
    to: `/${ADMIN_AUDIT_ROUTE}`,
    description: "Search, denials, SIEM sink status and export.",
    group: "access",
    permission: "audit.read",
  },
  // PRP-57: data sources, pricing and feature settings.
  {
    id: "producers",
    label: "Producers",
    to: `/${ADMIN_PRODUCERS_ROUTE}`,
    description: "Ingest producers: create, rotate the secret once, disable.",
    group: "sources",
    permission: "config.manage",
  },
  {
    id: "connectors",
    label: "Connectors",
    to: `/${ADMIN_CONNECTORS_ROUTE}`,
    description: "Connector configurations with credential references.",
    group: "sources",
    permission: "config.manage",
  },
  {
    id: "gateways",
    label: "Gateways",
    to: `/${ADMIN_GATEWAYS_ROUTE}`,
    description: "Register an API Management gateway.",
    group: "sources",
    permission: "config.manage",
  },
  {
    id: "catalog-import",
    label: "Catalog import",
    to: `/${ADMIN_CATALOG_IMPORT_ROUTE}`,
    description: "Import catalog entities, dry run first.",
    group: "sources",
    permission: "config.manage",
  },
  {
    id: "pricing",
    label: "Pricing",
    to: `/${ADMIN_PRICING_ROUTE}`,
    description: "Price sheets and budgets.",
    group: "money",
    permission: "config.manage",
  },
  {
    id: "features",
    label: "Features",
    to: `/${ADMIN_FEATURES_ROUTE}`,
    description: "Models and feature settings.",
    group: "money",
    permission: "config.manage",
  },
  {
    id: "review-policy",
    label: "Review policy",
    to: `/${ADMIN_REVIEW_POLICY_ROUTE}`,
    description: "Approval rules, SLAs and escalation for human review.",
    group: "oversight",
    permission: "config.manage",
  },
  // PRP-103 item 5: read-only interaction capture policies and status.
  {
    id: "capture",
    label: "Interaction capture",
    to: `/${ADMIN_CAPTURE_ROUTE}`,
    description: "Capture policies, capture status, off reasons and counters (read-only).",
    group: "sources",
    permission: "config.manage",
  },
  // PRP-107 item 7: notification channels, subscriptions and deliveries.
  {
    id: "notifications",
    label: "Notifications",
    to: `/${ADMIN_NOTIFICATIONS_ROUTE}`,
    description: "Channels, subscriptions and delivery status for governance alerts.",
    group: "oversight",
    permission: "config.manage",
  },
  // PRP-79 item 4: read-only quarantine records; replay stays the operator CLI.
  {
    id: "quarantine",
    label: "Quarantine",
    to: `/${ADMIN_QUARANTINE_ROUTE}`,
    description:
      "Events the pipeline set aside, with the reason and the replay command (read-only).",
    group: "health",
    permission: "config.manage",
  },
  // PRP-117 item 6: read-only estate connector coverage and freshness.
  {
    id: "coverage",
    label: "Coverage",
    to: `/${ADMIN_COVERAGE_ROUTE}`,
    description: "What each connector covers, how fresh it is and why it is not reporting.",
    group: "sources",
    permission: "config.manage",
  },
  // PRP-120 item 6: customer label sources, the label mapping and the labels no mapping covers.
  {
    id: "labels",
    label: "Customer labels",
    to: `/${ADMIN_LABELS_ROUTE}`,
    description:
      "Map the labels your catalog uses to sensitivity categories; see how far label sources reach.",
    group: "sources",
    permission: "config.manage",
  },
  // PRP-83 item 5: legal holds, data-subject requests and the residency report.
  {
    id: "lifecycle",
    label: "Holds and requests",
    to: `/${ADMIN_LIFECYCLE_ROUTE}`,
    description:
      "Place legal holds, ask for erasure or deletion with a dry run first, and see where domain data lives.",
    group: "oversight",
    permission: "lifecycle.manage",
  },
];
