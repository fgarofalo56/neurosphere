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

/** Moves focus to the main landmark (`#main-content`). Every layout renders it first. */
export function focusMain(): boolean {
  const main = document.getElementById(MAIN_ID);
  if (main === null) return false;
  main.focus();
  return true;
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
