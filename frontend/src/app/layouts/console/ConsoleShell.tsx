import {
  DrawerBody,
  Hamburger,
  OverlayDrawer,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Outlet } from "react-router";
import { NeuroSphereWordmark } from "../../../design-system";
import { CopilotDock } from "../../../features/copilot/CopilotDock";
import { SandboxBanner } from "../../../features/sandbox/SandboxBanner";
import { ErrorBoundary } from "../../ErrorBoundary";
import type { LayoutShellProps } from "../contract";
import { MAIN_ID } from "../shared/constants";
import { HeaderControls, HeaderLogo, LiveIndicator } from "../shared/HeaderControls";
import { SkipLink } from "../shared/SkipLink";
import { ConsoleNav } from "./ConsoleNav";
import { ConsolePalette } from "./ConsolePalette";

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
    rowGap: tokens.spacingVerticalXS,
    minHeight: "40px",
    paddingBlock: tokens.spacingVerticalXXS,
    paddingInline: tokens.spacingHorizontalM,
    backgroundColor: tokens.colorNeutralBackground2,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  spacer: { flexGrow: 1 },
  body: { display: "flex", flexGrow: 1, minHeight: 0 },
  main: {
    flexGrow: 1,
    minWidth: 0,
    paddingBlock: "14px",
    paddingInline: "16px",
    backgroundColor: tokens.colorNeutralBackground3,
    ":focus": { outlineStyle: "none" },
  },
  drawerBody: { padding: "0" },
});

/**
 * The Console shell (PRP-142 item 4): compact, dark-first. Header with the palette field, domain
 * switcher and account controls; an icon rail plus the page list of the current area (an overlay
 * under 720 px); one `main`; the one CopilotDock. It presents `model` and never filters entries.
 */
export function ConsoleShell({ model }: LayoutShellProps): ReactElement {
  const styles = useStyles();
  const [navOpen, setNavOpen] = useState(false);
  const compact = model.compact;

  return (
    <div className={styles.root} data-slot="console-shell">
      <SkipLink />
      <header className={styles.header}>
        {compact ? (
          <Hamburger aria-label="Open navigation" onClick={() => setNavOpen(true)} />
        ) : null}
        <NeuroSphereWordmark size={22} />
        <HeaderLogo />
        <ConsolePalette model={model} />
        <span className={styles.spacer} />
        <LiveIndicator />
        <HeaderControls />
      </header>
      <SandboxBanner />
      <div className={styles.body}>
        {compact ? (
          <OverlayDrawer
            open={navOpen}
            onOpenChange={(_event, data) => setNavOpen(data.open)}
            position="start"
          >
            <DrawerBody className={styles.drawerBody}>
              <ConsoleNav model={model} onNavigate={() => setNavOpen(false)} />
            </DrawerBody>
          </OverlayDrawer>
        ) : (
          <ConsoleNav model={model} onNavigate={() => undefined} />
        )}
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
