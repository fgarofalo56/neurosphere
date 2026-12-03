import { trailHref } from "../trail/paths";

/** Context handed to each related-link provider on the violation page. */
export interface ViolationLinkContext {
  readonly domainId: string;
  readonly violationId: string;
}

export interface ViolationLink {
  readonly label: string;
  readonly href: string;
}

export type ViolationLinkProvider = (ctx: ViolationLinkContext) => ViolationLink;

/**
 * Extension slot for the violation page's "Related" list (hidden while empty). PRP-109 appends
 * "Governance trail" (`/governance/trail?violation_id=`) here; the page renders whatever this
 * array holds, in order. Keep entries free of interaction content.
 */
export const VIOLATION_LINKS: readonly ViolationLinkProvider[] = [
  ({ violationId }) => ({ label: "Governance trail", href: trailHref(violationId) }),
];
