import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { MAIN_ID } from "./constants";

const useStyles = makeStyles({
  skip: {
    position: "absolute",
    insetInlineStart: tokens.spacingHorizontalM,
    insetBlockStart: "-100px",
    zIndex: 1000,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalL,
    backgroundColor: tokens.colorNeutralBackground1,
    color: tokens.colorNeutralForeground1,
    border: `${tokens.strokeWidthThick} solid ${tokens.colorStrokeFocus2}`,
    borderRadius: tokens.borderRadiusMedium,
    ":focus": { insetBlockStart: tokens.spacingVerticalM },
  },
});

/**
 * Moves focus to the main landmark (`#main-content`). Every layout renders it first. Returns true
 * only when focus really landed there: while a lazily loaded layout is still suspended, the old
 * shell's `main` is hidden and cannot take focus, so the caller tries again once the new one mounts.
 *
 * `scroll: false` moves focus without scrolling. A browser scrolls a focused element into view,
 * and a `main` taller than the viewport is scrolled to the top of it, which pushes a header that
 * is not sticky out of sight (issue 560). The skip link wants that scroll; a layout switch does not.
 */
export function focusMain({ scroll = true }: { readonly scroll?: boolean } = {}): boolean {
  const main = document.getElementById(MAIN_ID);
  if (main === null) return false;
  main.focus({ preventScroll: !scroll });
  return document.activeElement === main;
}

/** The first focusable element of every layout: "Skip to main content". */
export function SkipLink(): ReactElement {
  const styles = useStyles();
  return (
    <a
      href={`#${MAIN_ID}`}
      className={styles.skip}
      onClick={(event) => {
        event.preventDefault();
        focusMain();
      }}
    >
      Skip to main content
    </a>
  );
}
