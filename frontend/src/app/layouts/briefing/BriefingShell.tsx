import { Button, makeStyles, mergeClasses, tokens } from "@fluentui/react-components";
import {
  useCallback,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
} from "react";
import { NavLink, Outlet } from "react-router";
import { NeuroSphereWordmark, useUiLayout } from "../../../design-system";
import { CopilotDock } from "../../../features/copilot/CopilotDock";
import { SandboxBanner } from "../../../features/sandbox/SandboxBanner";
import { ErrorBoundary } from "../../ErrorBoundary";
import type { LayoutShellProps } from "../contract";
import { MAIN_ID } from "../shared/constants";
import { HeaderControls, HeaderLogo } from "../shared/HeaderControls";
import { SkipLink } from "../shared/SkipLink";
import { AllPagesSheet } from "./AllPagesSheet";
import { ALL_PAGES_LABEL, resolveTopItems } from "./topItems";

const MENU_LABEL = "Menu";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    minHeight: "100vh",
    backgroundColor: tokens.colorNeutralBackground2,
    color: tokens.colorNeutralForeground1,
  },
  header: {
    backgroundColor: tokens.colorNeutralBackground1,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  bar: {
    display: "flex",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalS,
    flexWrap: "wrap",
    boxSizing: "border-box",
    maxWidth: "1240px",
    marginInline: "auto",
    minHeight: "64px",
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalXL,
  },
  barCompact: { paddingInline: tokens.spacingHorizontalM, columnGap: tokens.spacingHorizontalS },
  brand: { display: "inline-flex", alignItems: "center", columnGap: tokens.spacingHorizontalS },
  nav: { display: "flex", alignItems: "center" },
  items: {
    display: "flex",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalXS,
    margin: 0,
    padding: 0,
    listStyleType: "none",
  },
  item: {
    display: "inline-flex",
    alignItems: "center",
    minHeight: "36px",
    paddingBlock: "0",
    paddingInline: tokens.spacingHorizontalL,
    borderRadius: "999px",
    color: tokens.colorNeutralForeground2,
    backgroundColor: "transparent",
    fontFamily: tokens.fontFamilyBase,
    fontSize: tokens.fontSizeBase400,
    fontWeight: tokens.fontWeightMedium,
    textDecorationLine: "none",
    cursor: "pointer",
    ":hover": {
      color: tokens.colorNeutralForeground1,
      backgroundColor: tokens.colorNeutralBackground1Hover,
    },
    ":focus-visible": {
      outlineStyle: "solid",
      outlineWidth: "2px",
      outlineColor: tokens.colorStrokeFocus2,
      outlineOffset: "1px",
    },
  },
  itemCurrent: {
    color: tokens.colorBrandForeground1,
    backgroundColor: tokens.colorBrandBackground2,
    fontWeight: tokens.fontWeightSemibold,
    ":hover": {
      color: tokens.colorBrandForeground1,
      backgroundColor: tokens.colorBrandBackground2Hover,
    },
  },
  spacer: { flexGrow: 1 },
  main: {
    flexGrow: 1,
    minWidth: 0,
    boxSizing: "border-box",
    width: "100%",
    maxWidth: "1240px",
    marginInline: "auto",
    paddingBlock: tokens.spacingVerticalXXXL,
    paddingInline: tokens.spacingHorizontalXXXL,
    ":focus": { outlineStyle: "none" },
  },
  mainCompact: {
    paddingBlock: tokens.spacingVerticalXL,
    paddingInline: tokens.spacingHorizontalL,
  },
});

const ARROWS: readonly string[] = ["ArrowRight", "ArrowLeft", "Home", "End"];

/**
 * Arrow-key movement along the top bar (a plain handler, not a Tabster Mover, which injects
 * aria-hidden focus sentinels). Tab order is unchanged: every item stays a tab stop.
 */
function useTopBarKeys(): (event: KeyboardEvent<HTMLElement>) => void {
  return useCallback((event: KeyboardEvent<HTMLElement>): void => {
    if (!ARROWS.includes(event.key) || event.altKey || event.ctrlKey || event.metaKey) return;
    const controls = Array.from(
      event.currentTarget.querySelectorAll<HTMLElement>("a[href], button[data-top-item]"),
    );
    const current = controls.indexOf(document.activeElement as HTMLElement);
    if (controls.length === 0 || current === -1) return;
    const last = controls.length - 1;
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? last
          : event.key === "ArrowRight"
            ? Math.min(current + 1, last)
            : Math.max(current - 1, 0);
    event.preventDefault();
    controls[next]?.focus();
  }, []);
}

/**
 * The Briefing shell: a top bar with five items (Briefing, Estate map, Agents and policies,
 * Sources, All pages), the "All pages" sheet, comfortable density and serif display headings
 * (set by the layout's typography through the shared primitives). Under 720 px the items fold
 * into one "Menu" button that opens the same sheet. Visibility comes from the shell model only.
 */
export function BriefingShell({ model }: LayoutShellProps): ReactElement {
  const styles = useStyles();
  const layout = useUiLayout();
  const [sheetOpen, setSheetOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const onKeyDown = useTopBarKeys();
  const compact = model.compact;
  const topItems = useMemo(() => resolveTopItems(model.items, model.domainId), [model]);
  const triggerLabel = compact ? MENU_LABEL : ALL_PAGES_LABEL;

  return (
    <div className={styles.root}>
      <SkipLink />
      <header className={styles.header}>
        <div className={mergeClasses(styles.bar, compact && styles.barCompact)}>
          <span className={styles.brand} style={{ fontFamily: layout.typography.displayFamily }}>
            <NeuroSphereWordmark size={26} />
            <HeaderLogo />
          </span>
          <nav aria-label="Primary" className={styles.nav} data-slot="navigation">
            <ul className={styles.items} onKeyDown={onKeyDown}>
              {compact
                ? null
                : topItems.map((item) => (
                    <li key={item.key}>
                      <NavLink
                        to={item.href}
                        end={item.to === "/"}
                        className={({ isActive }) =>
                          mergeClasses(styles.item, isActive && styles.itemCurrent)
                        }
                      >
                        {item.label}
                      </NavLink>
                    </li>
                  ))}
              <li>
                <Button
                  ref={triggerRef}
                  appearance="transparent"
                  className={styles.item}
                  data-top-item=""
                  aria-haspopup="dialog"
                  aria-expanded={sheetOpen}
                  onClick={() => setSheetOpen(true)}
                >
                  {triggerLabel}
                </Button>
              </li>
            </ul>
          </nav>
          <span className={styles.spacer} />
          <HeaderControls />
        </div>
      </header>
      <SandboxBanner />
      <AllPagesSheet
        model={model}
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        title={triggerLabel}
        triggerRef={triggerRef}
        {...(compact ? { topItems } : {})}
      />
      <main
        id={MAIN_ID}
        tabIndex={-1}
        className={mergeClasses(styles.main, compact && styles.mainCompact)}
      >
        <ErrorBoundary>
          <Outlet />
        </ErrorBoundary>
      </main>
      {/* Copilot slot: mounted once in the authenticated shell (PRP-19). */}
      <ErrorBoundary>
        <CopilotDock />
      </ErrorBoundary>
    </div>
  );
}
