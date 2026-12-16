import { Hamburger, NavDrawer, makeStyles, mergeClasses, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Outlet } from "react-router";
import { NeuroSphereWordmark, useUiStyle } from "../../../design-system";
import { CopilotDock } from "../../../features/copilot/CopilotDock";
import { SandboxBanner } from "../../../features/sandbox/SandboxBanner";
import { ErrorBoundary } from "../../ErrorBoundary";
import type { LayoutShellProps } from "../contract";
import { AllPagesNav } from "../shared/AllPagesNav";
import { MAIN_ID } from "../shared/constants";
import { HeaderControls, HeaderLogo, LiveIndicator } from "../shared/HeaderControls";
import { SkipLink } from "../shared/SkipLink";

// Today's shell body, moved unchanged out of Shell.tsx (PRP-142 item 1). `classic` stays the
// default until item 12 removes it, so not one pixel of it may change before then.

const NAV_WIDTH_OPS = "184px";
const NAV_WIDTH_ENTERPRISE = "248px";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    minHeight: "100vh",
    backgroundColor: tokens.colorNeutralBackground1,
    color: tokens.colorNeutralForeground1,
  },
  header: {
    display: "flex",
    alignItems: "center",
    flexWrap: "wrap",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalS,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalL,
    backgroundColor: tokens.colorNeutralBackground1,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  // Ops console: slim, dark-leaning, instrument-panel header (docs/design/prp-30 mockups).
  headerOps: {
    minHeight: "40px",
    paddingBlock: tokens.spacingVerticalXXS,
    paddingInline: tokens.spacingHorizontalM,
    backgroundColor: tokens.colorNeutralBackground2,
  },
  // Enterprise Fluent: taller, branded top edge, soft elevation.
  headerEnterprise: {
    minHeight: "56px",
    paddingInline: tokens.spacingHorizontalXL,
    borderTop: `3px solid ${tokens.colorBrandBackground}`,
    boxShadow: tokens.shadow4,
    position: "relative",
    zIndex: 1,
  },
  spacer: { flexGrow: 1 },
  body: { display: "flex", flexGrow: 1, minHeight: 0 },
  nav: { flexShrink: 0 },
  navOps: { width: NAV_WIDTH_OPS, backgroundColor: tokens.colorNeutralBackground2 },
  navEnterprise: { width: NAV_WIDTH_ENTERPRISE },
  main: {
    flexGrow: 1,
    minWidth: 0,
    ":focus": { outlineStyle: "none" },
  },
  mainOps: {
    paddingBlock: "14px",
    paddingInline: "16px",
    backgroundColor: tokens.colorNeutralBackground3,
  },
  mainEnterprise: {
    paddingBlock: tokens.spacingVerticalXXL,
    paddingInline: tokens.spacingHorizontalXXXL,
    // The mockups' canvas: cards (Background1) sit on a Background2 page. Pages use StatusPill
    // rather than brand-tint text, so contrast holds on it (verified by the a11y suite).
    backgroundColor: tokens.colorNeutralBackground2,
  },
});

function ShellNav({
  model,
  navOpen,
  setNavOpen,
}: LayoutShellProps & {
  readonly navOpen: boolean;
  readonly setNavOpen: (open: boolean) => void;
}): ReactElement {
  const styles = useStyles();
  const { id: styleId } = useUiStyle();
  const ops = styleId === "ops-console";
  const compact = model.compact;
  return (
    <NavDrawer
      aria-label="Primary"
      data-slot="navigation"
      className={
        compact ? undefined : mergeClasses(styles.nav, ops ? styles.navOps : styles.navEnterprise)
      }
      type={compact ? "overlay" : "inline"}
      open={compact ? navOpen : true}
      onOpenChange={(_event, data) => setNavOpen(data.open)}
      // Always set: Fluent fixes controlled or uncontrolled on the first render, when the current
      // page's entry may still be hidden because permissions have not loaded.
      selectedValue={model.selectedTo ?? ""}
    >
      <AllPagesNav model={model} onNavigate={() => setNavOpen(false)} />
    </NavDrawer>
  );
}

/**
 * The classic shell: skip link, header (product, logo slot, domain switcher, user menu), grouped
 * permission-aware navigation, `main`, and the one CopilotDock.
 */
export function ClassicShell({ model }: LayoutShellProps): ReactElement {
  const styles = useStyles();
  const [navOpen, setNavOpen] = useState(false);
  const { id: styleId } = useUiStyle();
  const ops = styleId === "ops-console";
  const compact = model.compact;

  return (
    <div className={styles.root}>
      <SkipLink />
      <header
        className={mergeClasses(styles.header, ops ? styles.headerOps : styles.headerEnterprise)}
      >
        {compact ? (
          <Hamburger aria-label="Open navigation" onClick={() => setNavOpen(true)} />
        ) : null}
        <NeuroSphereWordmark size={ops ? 22 : 28} />
        <HeaderLogo />
        <span className={styles.spacer} />
        <LiveIndicator />
        <HeaderControls />
      </header>
      <SandboxBanner />
      <div className={styles.body}>
        <ShellNav model={model} navOpen={navOpen} setNavOpen={setNavOpen} />
        <main
          id={MAIN_ID}
          tabIndex={-1}
          className={mergeClasses(styles.main, ops ? styles.mainOps : styles.mainEnterprise)}
        >
          <ErrorBoundary>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
      {/* Copilot slot: mounted once in the authenticated shell (PRP-19). */}
      <ErrorBoundary>
        <CopilotDock />
      </ErrorBoundary>
    </div>
  );
}
