import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { LogoSlot, getThemePack, useThemeStore, useUiStyle } from "../../../design-system";
import { DomainSwitcher } from "../../DomainSwitcher";
import { UserMenu } from "../../UserMenu";

// Moved unchanged from Shell.tsx.
const useStyles = makeStyles({
  logo: { maxHeight: "32px", maxWidth: "160px" },
  live: {
    display: "inline-flex",
    alignItems: "center",
    columnGap: "6px",
    fontFamily: tokens.fontFamilyMonospace,
    fontSize: "11px",
    color: tokens.colorNeutralForeground2,
    paddingInline: tokens.spacingHorizontalS,
    paddingBlock: "2px",
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusSmall,
  },
  liveDot: { width: "7px", height: "7px", borderRadius: "50%", flexShrink: 0 },
});

/** The active theme pack's header logo beside the mark; nothing at all when the pack ships none. */
export function HeaderLogo(): ReactElement | null {
  const styles = useStyles();
  const packId = useThemeStore((s) => s.packId);
  const { asset, altText } = getThemePack(packId).logos.header;
  if (asset === null) return null;
  return (
    <LogoSlot>
      <img src={asset.src} alt={altText} className={styles.logo} />
    </LogoSlot>
  );
}

/**
 * Ops-style "LIVE" label. Static: it carries no freshness figure and fetches nothing, so the
 * request set is identical in every UI style (presentation only).
 */
export function LiveIndicator(): ReactElement | null {
  const styles = useStyles();
  const { treatment, health } = useUiStyle();
  if (!treatment.liveIndicator) return null;
  return (
    <span className={styles.live} data-slot="live-indicator">
      <span
        className={styles.liveDot}
        style={{ backgroundColor: health.ok.icon, boxShadow: `0 0 6px 2px ${health.ok.icon}` }}
        aria-hidden="true"
      />
      LIVE
    </span>
  );
}

/**
 * The header controls every layout renders: the domain switcher and the account menu (layout,
 * theme mode, theme pack, sign out, with the sandbox switch beside it). A fragment, so it adds no
 * element of its own; the layout's header decides the arrangement.
 */
export function HeaderControls(): ReactElement {
  return (
    <>
      <DomainSwitcher />
      <UserMenu />
    </>
  );
}
