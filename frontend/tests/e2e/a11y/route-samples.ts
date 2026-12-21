import {
  DOMAIN_OK,
  DOMAIN_VIEWER,
  INTENT_ADVISORY,
  ITEM_MAKER_CHECKER,
  REC_RIGHT_SIZING,
  TRACE_COMPLETE,
} from "../../mock-api/server.ts";
import { AUDIT_DOMAIN_FINANCE } from "../../mock-api/features/audit.ts";
import { ADMIN_PRINCIPAL_ID } from "../../mock-api/features/admin-core.ts";
import {
  GOVPOLICY_DOMAIN,
  POLICY_DRAFT_ID,
  POLICY_PII_ID,
  VIOLATION_OPEN_ID,
} from "../../mock-api/features/governance-policy.ts";
import { TRAIL_COMPLETE_ID } from "../../mock-api/features/governance-trail.ts";
import { INTERACTION_ID } from "../../mock-api/features/interactions.ts";
import { APPROVAL_ENTITY } from "../../mock-api/features/catalog-approval.ts";
import { DOMAIN_MAP_INCIDENT } from "../../mock-api/features/map-topology.ts";
import { RISK_SYSTEM_ID } from "../../mock-api/features/risk.ts";
import { CARD_SUBJECT } from "../../mock-api/features/cards.ts";
import { INCIDENT_ID } from "../../mock-api/features/incidents.ts";
import { CAMPAIGN_ID } from "../../mock-api/features/attestation.ts";

// PRP-24 item 3: one or more concrete URLs for EVERY pattern in src/app/route-manifest.json. The
// spec fails when a manifest pattern has no sample here (or a sample names a pattern that is not
// in the manifest), so a new route cannot ship without an axe test.

export interface RouteSample {
  /** Pattern from route-manifest.json. */
  readonly pattern: string;
  /** Short label, unique per pattern. */
  readonly name: string;
  /** Concrete URL the mock API can serve. */
  readonly url: string;
  /** Selector that must be visible before axe runs (the state the page settles in). */
  readonly ready: string;
  /** Token persona for lanes whose spec needs one (`/audit` is an auditor-only page). */
  readonly persona?: string;
}

const domain = encodeURIComponent(DOMAIN_OK);
const q = (extra = ""): string => `domain_id=${domain}${extra}`;
const gq = (extra = ""): string => `domain_id=${encodeURIComponent(GOVPOLICY_DOMAIN)}${extra}`;
const REPORT_ID = "rpt-seed-own";
const ENTITY_ID = "commercial:e2e:catalog:agent:sample-agent";
const EDGE_ID = "commercial:e2e:edge:sample-agent/uses/sample-model";
const MCP_SERVER_ID = `mcp-${"a".repeat(32)}`;

export const ROUTE_SAMPLES: readonly RouteSample[] = [
  // The home page differs per layout (PRP-142), so it settles on the one `h1` every layout has.
  { pattern: "/", name: "home", url: `/?${q()}`, ready: "main h1" },
  { pattern: "/actions", name: "actions list", url: `/actions?${q()}`, ready: "main h1" },
  {
    pattern: "/actions/detail",
    name: "action detail",
    url: `/actions/detail?${q(`&intent_id=${INTENT_ADVISORY}`)}`,
    ready: "main h1",
  },
  {
    pattern: "/actions/propose",
    name: "action propose",
    url: `/actions/propose?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog/publication",
    name: "catalog publication",
    url: `/catalog/publication?${q()}`,
    ready: "main h1",
  },
  { pattern: "/dashboards/cost", name: "cost", url: `/dashboards/cost?${q()}`, ready: "main h1" },
  {
    pattern: "/dashboards/coverage",
    name: "coverage",
    url: `/dashboards/coverage?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/dashboards/latency",
    name: "latency",
    url: `/dashboards/latency?${q()}`,
    ready: "main h1",
  },
  { pattern: "/gateways", name: "gateways", url: `/gateways?${q()}`, ready: "main h1" },
  {
    pattern: "/gateways/detail",
    name: "gateway detail",
    url: `/gateways/detail?${q(`&gateway_id=gw-${"1".repeat(32)}`)}`,
    ready: "[data-testid='inventory-apis']",
  },
  // PRP-106 item 6: governance policy pages on the policy fixture domain (Viewer persona reads).
  {
    pattern: "/governance/policies",
    name: "governance policies",
    url: `/governance/policies?${gq()}`,
    ready: "[data-testid='policy-row']",
  },
  {
    pattern: "/governance/policy",
    name: "governance policy",
    url: `/governance/policy?${gq(`&policy_id=${POLICY_PII_ID}`)}`,
    ready: "[data-testid='version-diff']",
  },
  {
    pattern: "/governance/policy/edit",
    name: "governance policy editor",
    url: `/governance/policy/edit?${gq(`&policy_id=${POLICY_DRAFT_ID}`)}`,
    ready: "[data-testid='rule-card']",
  },
  {
    pattern: "/governance/violations",
    name: "governance violations",
    url: `/governance/violations?${gq()}`,
    ready: "[data-testid='violation-row']",
  },
  {
    pattern: "/governance/violation",
    name: "governance violation",
    url: `/governance/violation?${gq(`&violation_id=${VIOLATION_OPEN_ID}`)}`,
    ready: "[data-testid='violation-detail']",
  },
  {
    // PRP-109 item 3: the complete trail; `audit.read` is an auditor-only stand-in in the mock.
    pattern: "/governance/trail",
    name: "governance trail",
    url: `/governance/trail?violation_id=${TRAIL_COMPLETE_ID}`,
    ready: "[data-testid='trail-steps']",
    persona: "auditor",
  },
  {
    // PRP-112 item 6: the gateway bindings of the policy fixture domain (Viewer persona reads).
    pattern: "/governance/enforcement",
    name: "governance enforcement",
    url: `/governance/enforcement?${gq()}`,
    ready: "[data-testid='enforcement-binding']",
  },
  {
    pattern: "/governance/exceptions",
    name: "governance exceptions",
    url: `/governance/exceptions?${gq()}`,
    ready: "[data-testid='exception-row']",
  },
  // PRP-132 item 5: the incident list, one incident and the alert rules.
  {
    pattern: "/incidents",
    name: "incidents",
    url: `/incidents?${q()}`,
    ready: "[data-testid='incident-row']",
    persona: "Steward",
  },
  {
    pattern: "/incidents/detail",
    name: "incident detail",
    url: `/incidents/detail?${q(`&incident_id=${INCIDENT_ID}`)}`,
    ready: "[data-testid='incident-detail']",
    persona: "Steward",
  },
  {
    pattern: "/incidents/rules",
    name: "alert rules",
    url: `/incidents/rules?${q()}`,
    ready: "[data-testid='alert-rule-row']",
    persona: "admin",
  },
  // PRP-130 item 6: the owner's attestations, the campaigns and one campaign.
  {
    pattern: "/attestations",
    name: "my attestations",
    url: `/attestations?${q()}`,
    ready: "[data-testid='attestation-row']",
    persona: "Steward",
  },
  {
    pattern: "/attestations/campaigns",
    name: "attestation campaigns",
    url: `/attestations/campaigns?${q()}`,
    ready: "[data-testid='campaign-row']",
    persona: "Steward",
  },
  {
    pattern: "/attestations/campaigns/detail",
    name: "attestation campaign",
    url: `/attestations/campaigns/detail?${q(`&campaign=${CAMPAIGN_ID}`)}`,
    ready: "[data-testid='campaign-detail']",
    persona: "Steward",
  },
  // PRP-104 item 6: the interaction explorer with one record open (Viewer persona: metadata only).
  {
    pattern: "/interactions",
    name: "interaction explorer",
    url: `/interactions?${q(`&interaction_id=${INTERACTION_ID}`)}`,
    ready: "[data-testid='interaction-detail']",
  },
  {
    pattern: "/map",
    name: "map",
    url: `/map?${q()}`,
    ready: "[data-testid='map-canvas'][data-node-count]:not([data-node-count='0'])",
  },
  {
    pattern: "/map/table",
    name: "map table",
    url: `/map/table?${q()}`,
    ready: "[role='treegrid']",
  },
  { pattern: "/mcp-admin", name: "mcp admin", url: "/mcp-admin", ready: "main h1" },
  {
    pattern: "/mcp-admin/server",
    name: "mcp server",
    url: `/mcp-admin/server?server_id=${MCP_SERVER_ID}`,
    ready: "main h1",
  },
  { pattern: "/quality", name: "quality", url: `/quality?${q()}`, ready: "main h1" },
  {
    pattern: "/recommendations",
    name: "recommendations list",
    url: `/recommendations?${q()}`,
    ready: "main h1",
  },
  // PRP-75: the pre-search state; the results state is scanned by agent-match.spec.ts because a
  // sample is a URL and cannot drive the form.
  {
    pattern: "/recommendations/find",
    name: "find an agent",
    url: `/recommendations/find?${q()}`,
    ready: "[data-testid='match-task-input']",
  },
  {
    pattern: "/recommendations/detail",
    name: "recommendation detail",
    url: `/recommendations/detail?${q(`&recommendation_id=${encodeURIComponent(REC_RIGHT_SIZING)}`)}`,
    ready: "main h1",
  },
  {
    pattern: "/reconciliation",
    name: "reconciliation",
    url: `/reconciliation?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/replay/traces",
    name: "trace replay",
    url: `/replay/traces?${q(`&trace_id=${TRACE_COMPLETE}`)}`,
    ready: "main h1",
  },
  { pattern: "/reports", name: "reports list", url: `/reports?${q()}`, ready: "main h1" },
  {
    pattern: "/reports/view",
    name: "report view",
    url: `/reports/view?${q(`&report_id=${REPORT_ID}`)}`,
    ready: "main h1",
  },
  { pattern: "/review", name: "review list", url: `/review?${q()}`, ready: "main h1" },
  {
    pattern: "/review/item",
    name: "review item",
    url: `/review/item?${q(`&item_id=${ITEM_MAKER_CHECKER}`)}`,
    ready: "main h1",
  },
  {
    pattern: "/risk",
    name: "AI system register",
    url: `/risk?${q()}`,
    ready: "[data-testid='risk-system-row']",
    persona: "Steward",
  },
  {
    pattern: "/risk/system",
    name: "AI system detail",
    url: `/risk/system?${q(`&system=${RISK_SYSTEM_ID}`)}`,
    ready: "[data-testid='recorded-tier']",
    persona: "Steward",
  },
  {
    pattern: "/cards",
    name: "agent and model card",
    url: `/cards?${q(`&kind=agent-versions&subject=${encodeURIComponent(CARD_SUBJECT)}`)}`,
    ready: "[data-testid='card-row']",
    persona: "Steward",
  },
  { pattern: "/sandbox", name: "sandbox page", url: `/sandbox?${q()}`, ready: "main h1" },
  {
    pattern: "/workspaces/admin",
    name: "admin workspace",
    url: `/workspaces/admin?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/workspaces/analyst",
    name: "analyst workspace",
    url: `/workspaces/analyst?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/workspaces/auditor",
    name: "auditor workspace",
    url: `/workspaces/auditor?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/workspaces/steward",
    name: "steward workspace",
    url: `/workspaces/steward?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/workspaces/viewer",
    name: "viewer workspace",
    url: `/workspaces/viewer?domain_id=${encodeURIComponent(DOMAIN_VIEWER)}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog",
    name: "catalog explorer",
    url: `/catalog?${q()}`,
    // PRP-76: wait for the completeness tile's numbers so axe covers the settled tile.
    ready: "[data-testid='completeness-all_three-ratio']",
  },
  {
    pattern: "/catalog/entity",
    name: "catalog entity",
    url: `/catalog/entity?${q(`&entity_id=${encodeURIComponent(ENTITY_ID)}`)}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog/entity",
    name: "agent approval",
    url: `/catalog/entity?${q(`&entity_id=${encodeURIComponent(APPROVAL_ENTITY)}`)}`,
    ready: "[data-testid='agent-approval-panel'] table",
    persona: "Steward",
  },
  {
    pattern: "/catalog/edge",
    name: "relationship edge",
    url: `/catalog/edge?${q(`&edge_id=${encodeURIComponent(EDGE_ID)}`)}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog/recertifications",
    name: "recertifications",
    url: `/catalog/recertifications?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog/review-queue",
    name: "review queue",
    url: `/catalog/review-queue?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog/access",
    name: "data access",
    url: `/catalog/access?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog/stale-agents",
    name: "stale agents",
    url: `/catalog/stale-agents?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/catalog/undeclared",
    name: "undeclared agents",
    url: `/catalog/undeclared?${q()}`,
    ready: "[data-testid='undeclared-row']",
    persona: "Steward",
  },
  {
    pattern: "/audit",
    name: "audit log",
    // audit_domain must be one of the mock audit domains, not the caller's data domain.
    url: `/audit?audit_domain=${encodeURIComponent(AUDIT_DOMAIN_FINANCE)}`,
    ready: "main h1",
    persona: "auditor",
  },
  {
    pattern: "/compliance",
    name: "compliance evidence",
    url: `/compliance?compliance_domain=${encodeURIComponent(AUDIT_DOMAIN_FINANCE)}&framework=nist_ai_rmf`,
    ready: "[data-testid='bundle-body']",
    persona: "auditor",
  },
  {
    pattern: "/compliance/control",
    name: "compliance control",
    url: `/compliance/control?compliance_domain=${encodeURIComponent(AUDIT_DOMAIN_FINANCE)}&framework=nist_ai_rmf&control=nist-ai-rmf.govern-2`,
    ready: "[data-testid='control-detail']",
    persona: "auditor",
  },
  {
    pattern: "/finops/forecast",
    name: "finops forecast",
    url: `/finops/forecast?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/finops/chargeback",
    name: "finops chargeback",
    url: `/finops/chargeback?${q()}`,
    ready: "[data-testid='cost-center-row']",
  },
  {
    pattern: "/metrics/product",
    name: "product metrics",
    url: `/metrics/product?${q()}`,
    ready: "[data-testid='block-recommendation_acceptance']",
  },
  {
    pattern: "/federation",
    name: "federation",
    url: `/federation?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/deploy",
    name: "deployment",
    url: `/deploy?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/deploy/capabilities",
    name: "deployment capabilities",
    url: `/deploy/capabilities?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/evaluations",
    name: "evaluation results",
    url: `/evaluations?${q()}`,
    ready: "main h1",
  },
  {
    pattern: "/admin/execution-control",
    name: "execution control",
    url: `/admin/execution-control?${q()}`,
    ready: "main h1",
  },
  // PRP-53: the admin console pages need the Admin persona (Viewer settles in a forbidden state).
  {
    pattern: "/admin/identity",
    name: "admin identity",
    url: "/admin/identity",
    ready: "[data-testid='principal-row']",
    persona: "admin",
  },
  {
    pattern: "/admin/identity/principal",
    name: "admin principal",
    url: `/admin/identity/principal?principal_id=${encodeURIComponent(ADMIN_PRINCIPAL_ID)}`,
    ready: "[data-testid='principal-etag']",
    persona: "admin",
  },
  {
    pattern: "/admin/domains",
    name: "admin domains",
    url: "/admin/domains",
    ready: "[data-testid='domain-row']",
    persona: "admin",
  },
  {
    pattern: "/admin/system",
    name: "admin system",
    url: "/admin/system",
    ready: "[data-testid='setting-row']",
    persona: "admin",
  },
  {
    pattern: "/admin/audit",
    name: "admin audit",
    url: "/admin/audit",
    ready: "[data-testid='audit-row']",
    persona: "admin",
  },
  // PRP-57: admin console part 2 (Admin persona; the mock gates every route on `admin`).
  {
    pattern: "/admin/sources/producers",
    name: "admin producers",
    url: "/admin/sources/producers",
    ready: "[data-testid='producer-row']",
    persona: "admin",
  },
  {
    pattern: "/admin/sources/connectors",
    name: "admin connectors",
    url: "/admin/sources/connectors",
    ready: "[data-testid='connector-row']",
    persona: "admin",
  },
  {
    pattern: "/admin/gateways",
    name: "admin gateway registration",
    url: "/admin/gateways",
    ready: "form",
    persona: "admin",
  },
  {
    pattern: "/admin/catalog-import",
    name: "admin catalog import",
    url: "/admin/catalog-import",
    ready: "main h1",
    persona: "admin",
  },
  {
    pattern: "/admin/pricing",
    name: "admin pricing",
    url: "/admin/pricing",
    ready: "[data-testid='budget-row']",
    persona: "admin",
  },
  // PRP-83 item 5: holds, data-subject requests and the residency card.
  {
    pattern: "/admin/lifecycle",
    name: "admin holds and requests",
    url: "/admin/lifecycle",
    ready: "[data-testid='mode-banner']",
    persona: "admin",
  },
  {
    pattern: "/admin/features",
    name: "admin features",
    url: "/admin/features",
    ready: "[data-testid='setting-card'][data-key='write_targets']",
    persona: "admin",
  },
  {
    pattern: "/admin/review-policy",
    name: "admin review policy",
    url: "/admin/review-policy",
    ready: "[data-testid='effective-policy']",
    persona: "admin",
  },
  // PRP-77: the map and the table with the filter bar SET (the filters live in the URL). The
  // impact view has no URL state, so axe runs on it in map-live/a11y.spec.ts. Appended after the
  // first sample of each pattern, so `find` by pattern in the theme and visual specs is unchanged.
  {
    pattern: "/map",
    name: "map filtered",
    url: `/map?domain_id=${encodeURIComponent(DOMAIN_MAP_INCIDENT)}&environment=production&cloud=commercial`,
    ready: "[data-testid='map-canvas'][data-node-count]:not([data-node-count='0'])",
  },
  {
    pattern: "/map/table",
    name: "map table filtered",
    url: `/map/table?domain_id=${encodeURIComponent(DOMAIN_MAP_INCIDENT)}&environment=production&cloud=commercial`,
    ready: "[role='treegrid']",
  },
  // PRP-103 item 5: read-only interaction capture (Admin persona; the mock gates on `admin`).
  {
    pattern: "/admin/capture",
    name: "admin interaction capture",
    url: "/admin/capture",
    ready: "[data-testid='capture-policy-row']",
    persona: "admin",
  },
  // PRP-107 item 7: notification channels (Admin persona; the mock gates on `admin`).
  {
    pattern: "/admin/notifications",
    name: "admin notifications",
    url: "/admin/notifications",
    ready: "[data-testid='channel-row']",
    persona: "admin",
  },
  // PRP-79 item 4: read-only quarantine records (Admin persona; the mock gates on `admin`).
  {
    pattern: "/admin/quarantine",
    name: "admin quarantine",
    url: "/admin/quarantine",
    ready: "[data-testid='quarantine-row']",
    persona: "admin",
  },
  // PRP-117 item 6: read-only estate connector coverage (Admin persona; the mock gates on `admin`).
  {
    pattern: "/admin/sources/coverage",
    name: "admin coverage",
    url: "/admin/sources/coverage",
    ready: "[data-testid='coverage-row']",
    persona: "admin",
  },
  // PRP-120 item 6: customer labels (the mock needs a selected domain; the banner is the marker).
  {
    pattern: "/admin/labels",
    name: "admin customer labels",
    url: "/admin/labels",
    ready: "[data-testid='label-banner']",
    persona: "admin",
  },
];

/** Representative routes for the theme pack matrix (home, a dashboard, map table, reports view, sandbox). */
export const THEME_MATRIX_PATTERNS = [
  "/",
  "/dashboards/cost",
  "/map/table",
  "/reports/view",
  "/sandbox",
] as const;
