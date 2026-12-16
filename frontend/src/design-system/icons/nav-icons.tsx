import type { ReactElement } from "react";

/**
 * PRP-142 placeholder created by item 1 so the barrel never changes; item 2 owns this folder and
 * draws one inline SVG per name (no icon package, clarification 12). Until then every name renders
 * the same neutral glyph. Icons are decorative: the control that holds one carries the name.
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

export function NavIcon({ name, size = 20 }: NavIconProps): ReactElement {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={size}
      height={size}
      viewBox="0 0 20 20"
      data-icon={name}
    >
      <rect
        x="3"
        y="3"
        width="14"
        height="14"
        rx="3"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
      />
    </svg>
  );
}
