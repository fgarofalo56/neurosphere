import {
  Button,
  DrawerBody,
  DrawerHeader,
  DrawerHeaderTitle,
  Nav,
  OverlayDrawer,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useEffect, useRef, useState, type ReactElement, type RefObject } from "react";
import { NavLink } from "react-router";
import type { ShellModel } from "../contract";
import { AllPagesNav } from "../shared/AllPagesNav";
import { ALL_PAGES_LABEL, type BriefingTopItem } from "./topItems";

const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";

/** True while the user asks for reduced motion; the sheet then opens with no animation. */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () => typeof window.matchMedia === "function" && window.matchMedia(REDUCED_MOTION).matches,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const query = window.matchMedia(REDUCED_MOTION);
    const onChange = (): void => setReduced(query.matches);
    query.addEventListener("change", onChange);
    onChange();
    return () => query.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

const useStyles = makeStyles({
  surface: { width: "min(420px, 100vw)" },
  topList: {
    listStyleType: "none",
    margin: 0,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalM,
    display: "flex",
    flexDirection: "column",
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  topLink: {
    display: "block",
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalS,
    minHeight: "24px",
    borderRadius: tokens.borderRadiusMedium,
    color: tokens.colorNeutralForeground1,
    textDecorationLine: "none",
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { backgroundColor: tokens.colorNeutralBackground1Hover },
    ":focus-visible": {
      outlineStyle: "solid",
      outlineWidth: "2px",
      outlineColor: tokens.colorStrokeFocus2,
    },
  },
});

export interface AllPagesSheetProps {
  readonly model: ShellModel;
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  /** Sheet heading and accessible name: "All pages" (or "Menu" on a narrow screen). */
  readonly title: string;
  /** The top items, listed first on a narrow screen where the top bar has no room for them. */
  readonly topItems?: readonly BriefingTopItem[];
  /** The control that opened the sheet; it gets focus back when the sheet closes. */
  readonly triggerRef: RefObject<HTMLButtonElement | null>;
}

/**
 * The "All pages" sheet: a modal Fluent `OverlayDrawer` holding the shared `AllPagesNav`, so it
 * lists exactly the entries the shell model allows. A modal drawer traps focus and closes with
 * Escape; choosing a link closes it; focus goes back to the trigger. No Tabster Mover on the list.
 */
export function AllPagesSheet({
  model,
  open,
  onOpenChange,
  title,
  topItems,
  triggerRef,
}: AllPagesSheetProps): ReactElement {
  const styles = useStyles();
  const reduced = usePrefersReducedMotion();
  const wasOpen = useRef(open);

  // Return focus to the trigger once the sheet has closed (Escape, close button or a followed link).
  useEffect(() => {
    const closed = wasOpen.current && !open;
    wasOpen.current = open;
    if (!closed) return undefined;
    const handle = window.setTimeout(() => triggerRef.current?.focus(), 0);
    return () => window.clearTimeout(handle);
  }, [open, triggerRef]);

  const close = (): void => onOpenChange(false);
  const motion = reduced ? { surfaceMotion: null, backdropMotion: null } : {};

  return (
    <OverlayDrawer
      open={open}
      position="start"
      size="small"
      modalType="modal"
      aria-label={title}
      className={styles.surface}
      onOpenChange={(_event, data) => onOpenChange(data.open)}
      {...motion}
    >
      <DrawerHeader>
        <DrawerHeaderTitle
          action={
            <Button appearance="subtle" onClick={close}>
              Close
            </Button>
          }
        >
          {title}
        </DrawerHeaderTitle>
      </DrawerHeader>
      <DrawerBody>
        {topItems === undefined || topItems.length === 0 ? null : (
          <ul className={styles.topList} data-testid="briefing-sheet-top-items">
            {topItems.map((item) => (
              <li key={item.key}>
                <NavLink
                  to={item.href}
                  end={item.to === "/"}
                  className={styles.topLink}
                  onClick={close}
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        )}
        {/* A plain Nav (a div): the one "Primary" landmark is the top bar's nav, not this list. */}
        <Nav selectedValue={model.selectedTo ?? ""} aria-label={ALL_PAGES_LABEL}>
          <AllPagesNav model={model} onNavigate={close} />
        </Nav>
      </DrawerBody>
    </OverlayDrawer>
  );
}
