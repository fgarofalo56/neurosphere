import type { RouteObject } from "react-router";
import type { NavItem } from "../../app/routes";
import { CampaignDetailPage } from "./CampaignDetailPage";
import { CampaignsPage } from "./CampaignsPage";
import { MyAttestationsPage } from "./MyAttestationsPage";
import { ATTESTATIONS_ROUTE, CAMPAIGNS_ROUTE, CAMPAIGN_DETAIL_ROUTE } from "./paths";
import { STRINGS } from "./strings";

export const attestationRoutes: RouteObject[] = [
  { path: ATTESTATIONS_ROUTE, element: <MyAttestationsPage /> },
  { path: CAMPAIGNS_ROUTE, element: <CampaignsPage /> },
  { path: CAMPAIGN_DETAIL_ROUTE, element: <CampaignDetailPage /> },
];

/** Navigation is a usability aid only; the API decides access on every request. */
export function attestationNavItems(): NavItem[] {
  return [
    { to: `/${ATTESTATIONS_ROUTE}`, label: STRINGS.navLabel, permission: "data.read" },
    { to: `/${CAMPAIGNS_ROUTE}`, label: STRINGS.campaignsNavLabel, permission: "data.read" },
  ];
}
