import type { ReactElement } from "react";

/**
 * Inline SVG navigation icons, one per navigation group plus the shell's own glyphs (no icon
 * package, clarification 12). Icons are decorative: the control that holds one carries the
 * accessible name. All glyphs are 20 by 20, stroked with `currentColor`.
 */
export const NAV_ICON_NAMES = [
  "overview",
  "cost",
  "agents",
  "quality",
  "review",
  "governance",
  "reports",
  "platform",
  "admin",
  "pages",
  "search",
  "map",
  "assistant",
] as const;
export type NavIconName = (typeof NAV_ICON_NAMES)[number];

export interface NavIconProps {
  readonly name: NavIconName;
  /** Pixel size of the square icon (default 20). */
  readonly size?: number;
}

const GLYPHS: Readonly<Record<NavIconName, ReactElement>> = {
  // A house-like outline: the landing page.
  overview: <path d="M3 9.5L10 3l7 6.5V17H12v-4.5H8V17H3z" />,
  // A coin with a bar: spend.
  cost: (
    <>
      <circle cx="10" cy="10" r="7" />
      <path d="M10 6v8M12.2 7.6c-.5-.5-1.3-.8-2.2-.8-1.2 0-2.1.6-2.1 1.5 0 2.1 4.4.9 4.4 3 0 .9-.9 1.5-2.3 1.5-.9 0-1.8-.3-2.3-.9" />
    </>
  ),
  // A node linked to two others: agents in an estate.
  agents: (
    <>
      <circle cx="10" cy="6" r="2.5" />
      <circle cx="4.5" cy="15" r="2" />
      <circle cx="15.5" cy="15" r="2" />
      <path d="M8.6 8.1L5.5 13.2M11.4 8.1l3.1 5.1" />
    </>
  ),
  // A check inside a shield-less badge: quality.
  quality: (
    <>
      <circle cx="10" cy="10" r="7" />
      <path d="M6.8 10.2l2.2 2.2 4.2-4.6" />
    </>
  ),
  // A tray with a tick: items waiting for a decision.
  review: (
    <>
      <path d="M3 11l2-6h10l2 6v5H3z" />
      <path d="M3 11h4.5a2.5 2.5 0 005 0H17" />
    </>
  ),
  // A shield: governance.
  governance: (
    <>
      <path d="M10 2.5l6 2.2v4.6c0 3.7-2.5 6.5-6 8.2-3.5-1.7-6-4.5-6-8.2V4.7z" />
      <path d="M7.4 9.8l1.9 1.9 3.4-3.6" />
    </>
  ),
  // A page with lines: reports.
  reports: (
    <>
      <path d="M5 2.5h7l3.5 3.5V17.5H5z" />
      <path d="M11.5 2.8V6.5h3.7M7.5 10h5M7.5 13h5" />
    </>
  ),
  // Stacked layers: the platform.
  platform: (
    <>
      <path d="M10 3l7 3.5-7 3.5-7-3.5z" />
      <path d="M3 10l7 3.5 7-3.5M3 13.5L10 17l7-3.5" />
    </>
  ),
  // A gear: admin.
  admin: (
    <>
      <circle cx="10" cy="10" r="2.5" />
      <path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4" />
    </>
  ),
  // A 2 by 2 grid: all pages.
  pages: (
    <>
      <rect x="3" y="3" width="6" height="6" rx="1.2" />
      <rect x="11" y="3" width="6" height="6" rx="1.2" />
      <rect x="3" y="11" width="6" height="6" rx="1.2" />
      <rect x="11" y="11" width="6" height="6" rx="1.2" />
    </>
  ),
  // A magnifier.
  search: (
    <>
      <circle cx="8.5" cy="8.5" r="5" />
      <path d="M12.3 12.3L17 17" />
    </>
  ),
  // A folded map.
  map: (
    <>
      <path d="M3 5l4.5-2 5 2 4.5-2v12l-4.5 2-5-2L3 17z" />
      <path d="M7.5 3v12M12.5 5v12" />
    </>
  ),
  // A speech bubble: the assistant.
  assistant: (
    <>
      <path d="M3.5 4h13a1 1 0 011 1v8a1 1 0 01-1 1H9l-4 3v-3H3.5a1 1 0 01-1-1V5a1 1 0 011-1z" />
      <path d="M6.5 8h7M6.5 11h4" />
    </>
  ),
};

export function NavIcon({ name, size = 20 }: NavIconProps): ReactElement {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      data-icon={name}
    >
      {GLYPHS[name]}
    </svg>
  );
}
