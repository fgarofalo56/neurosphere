import { Input, makeStyles, tokens } from "@fluentui/react-components";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactElement } from "react";
import { Outlet } from "react-router";
import { NavIcon, NeuroSphereWordmark } from "../../../design-system";
import { SandboxBanner } from "../../../features/sandbox/SandboxBanner";
import { ErrorBoundary } from "../../ErrorBoundary";
import type { LayoutShellProps } from "../contract";
import { MAIN_ID } from "../shared/constants";
import { HeaderControls, HeaderLogo, LiveIndicator } from "../shared/HeaderControls";
import { PagePalette } from "../shared/PagePalette";
import { SkipLink } from "../shared/SkipLink";
import { AllPagesDrawer } from "./AllPagesDrawer";
import { AssistantPanel, HEADER_HEIGHT } from "./AssistantPanel";
import { TaskRail } from "./TaskRail";

const RAIL_WIDTH = "244px";
const ASSISTANT_WIDTH = "320px";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    minHeight: "100vh",
    backgroundColor: tokens.colorNeutralBackground2,
    color: tokens.colorNeutralForeground1,
  },
  header: {
    display: "flex",
    alignItems: "center",
    flexWrap: "wrap",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalS,
    minHeight: HEADER_HEIGHT,
    boxSizing: "border-box",
    paddingBlock: tokens.spacingVerticalXS,
    paddingInline: tokens.spacingHorizontalL,
    backgroundColor: tokens.colorNeutralBackground1,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  search: { flexGrow: 1, maxWidth: "560px", minWidth: "200px" },
  spacer: { flexGrow: 1 },
  body: {
    display: "grid",
    flexGrow: 1,
    minHeight: 0,
    gridTemplateColumns: `${RAIL_WIDTH} minmax(0, 1fr) ${ASSISTANT_WIDTH}`,
    "@media (max-width: 720px)": { gridTemplateColumns: "minmax(0, 1fr)" },
  },
  main: {
    minWidth: 0,
    paddingBlock: tokens.spacingVerticalM,
    paddingInline: tokens.spacingHorizontalM,
    ":focus": { outlineStyle: "none" },
  },
});

/** True for Ctrl K (Cmd K on a Mac): the palette shortcut. */
function isPaletteShortcut(event: globalThis.KeyboardEvent): boolean {
  return (event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k";
}

/**
 * The Map layout shell (PRP-142, mockup C): a task rail (the one "Primary" landmark), a centre
 * pane where the home or any page route renders, and the assistant in a side panel. The header
 * has a page search (Ctrl K) beside the shared domain switcher and account menu. The canvas is
 * not kept running behind a page (Clarification 9): the home owns it, and it unmounts with the
 * home. Entries come from the one `ShellModel`; nothing is filtered again here.
 */
export function MapShell({ model }: LayoutShellProps): ReactElement {
  const styles = useStyles();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [browseOpen, setBrowseOpen] = useState(false);
  const browseButton = useRef<HTMLButtonElement>(null);

  // Dismissing the drawer (Escape, Close) returns focus to its opener; following a link does not.
  const closeBrowse = (dismissed: boolean): void => {
    setBrowseOpen(false);
    if (dismissed) setTimeout(() => browseButton.current?.focus(), 0);
  };

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent): void => {
      if (!isPaletteShortcut(event)) return;
      event.preventDefault();
      setPaletteOpen(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const onSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    if (event.key === "Enter" || event.key === "ArrowDown") {
      event.preventDefault();
      setPaletteOpen(true);
    }
  };

  return (
    <div className={styles.root} data-slot="map-shell">
      <SkipLink />
      <header className={styles.header}>
        <NeuroSphereWordmark size={24} />
        <HeaderLogo />
        <Input
          className={styles.search}
          readOnly
          value=""
          placeholder="Search pages (Ctrl K)"
          aria-label="Search pages"
          aria-haspopup="dialog"
          contentBefore={<NavIcon name="search" size={16} />}
          onClick={() => setPaletteOpen(true)}
          onKeyDown={onSearchKeyDown}
        />
        <span className={styles.spacer} />
        <LiveIndicator />
        <HeaderControls />
      </header>
      <SandboxBanner />
      <div className={styles.body}>
        <TaskRail model={model} onBrowseAll={() => setBrowseOpen(true)} browseRef={browseButton} />
        <main id={MAIN_ID} tabIndex={-1} className={styles.main}>
          <ErrorBoundary>
            <Outlet />
          </ErrorBoundary>
        </main>
        <AssistantPanel />
      </div>
      <PagePalette model={model} open={paletteOpen} onOpenChange={setPaletteOpen} />
      <AllPagesDrawer model={model} open={browseOpen} onClose={closeBrowse} />
    </div>
  );
}
