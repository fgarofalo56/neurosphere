import { Nav, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Outlet } from "react-router";
import { NeuroSphereWordmark } from "../../../design-system";
import { CopilotDock } from "../../../features/copilot/CopilotDock";
import { SandboxBanner } from "../../../features/sandbox/SandboxBanner";
import { ErrorBoundary } from "../../ErrorBoundary";
import type { LayoutShellProps } from "../contract";
import { AllPagesNav } from "./AllPagesNav";
import { MAIN_ID } from "./constants";
import { HeaderControls, HeaderLogo, LiveIndicator } from "./HeaderControls";
import { SkipLink } from "./SkipLink";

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
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalL,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  spacer: { flexGrow: 1 },
  body: { display: "flex", flexGrow: 1, minHeight: 0 },
  nav: { width: "248px", flexShrink: 0 },
  main: { flexGrow: 1, minWidth: 0, padding: tokens.spacingHorizontalXL },
});

/**
 * The bare contract shell the `console`, `briefing` and `map` placeholder modules use until their
 * items replace them (`ready: false`, so no user sees it). It renders exactly what the contract
 * asks of every layout and nothing else.
 */
export function PlaceholderShell({ model }: LayoutShellProps): ReactElement {
  const styles = useStyles();
  return (
    <div className={styles.root}>
      <SkipLink />
      <header className={styles.header}>
        <NeuroSphereWordmark size={24} />
        <HeaderLogo />
        <LiveIndicator />
        <span className={styles.spacer} />
        <HeaderControls />
      </header>
      <SandboxBanner />
      <div className={styles.body}>
        {/* Fluent Nav renders a plain div: the landmark role is set here, as NavDrawer does. */}
        <Nav
          role="navigation"
          aria-label="Primary"
          className={styles.nav}
          selectedValue={model.selectedTo ?? ""}
        >
          <AllPagesNav model={model} onNavigate={() => undefined} />
        </Nav>
        <main id={MAIN_ID} tabIndex={-1} className={styles.main}>
          <ErrorBoundary>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
      <ErrorBoundary>
        <CopilotDock />
      </ErrorBoundary>
    </div>
  );
}
