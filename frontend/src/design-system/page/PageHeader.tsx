import { Text, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement, ReactNode } from "react";
import { HelpPopover } from "../components/HelpPopover";
import { useLayoutPresentation } from "../components/useLayoutPresentation";
import { checkPageSummary } from "./summary";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-start",
    justifyContent: "space-between",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalS,
  },
  text: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalXS,
    minWidth: 0,
  },
  title: {
    margin: 0,
    fontSize: tokens.fontSizeHero700,
    lineHeight: tokens.lineHeightHero700,
    fontWeight: tokens.fontWeightSemibold,
  },
  summaryRow: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalXS,
  },
  actions: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalS,
  },
});

export interface PageHeaderProps {
  /** Page title, rendered as the page's single `h1`. */
  readonly title: string;
  /**
   * One sentence of at most 160 characters saying what the page shows. Replaces `description`;
   * when both are given, `summary` wins.
   */
  readonly summary?: string;
  /**
   * Caveats and longer explanation, shown in a popover opened by a labelled button, so the page
   * top stays one sentence.
   */
  readonly help?: ReactNode;
  /** Accessible name of the help button. Defaults to "About this page". */
  readonly helpLabel?: string;
  /**
   * Older name of `summary`. Same rule: one sentence, at most 160 characters; a longer or
   * multi-sentence string logs a warning in development (it still renders). A React element is
   * still accepted (deprecated, for the one existing caller that passes a link); the rule applies
   * to strings only.
   */
  readonly description?: string | ReactElement;
  /** Page-level actions (buttons, menus), aligned to the end. */
  readonly actions?: ReactNode;
  /** `id` placed on the `h1`, so a wrapping region can use `aria-labelledby`. */
  readonly titleId?: string;
}

/** Title, summary, optional help and actions row of a page. Use through `PageTemplate` unless you need it alone. */
export function PageHeader({
  title,
  summary,
  help,
  helpLabel = "About this page",
  description,
  actions,
  titleId,
}: PageHeaderProps): ReactElement {
  const styles = useStyles();
  const { displayFamily, displayWeight } = useLayoutPresentation();
  const sentence: string | ReactElement | undefined = summary ?? description;
  if (typeof sentence === "string") {
    checkPageSummary(sentence, summary === undefined ? "description" : "summary");
  }
  const sentenceNode =
    sentence === undefined ? null : <Text data-slot="page-summary">{sentence}</Text>;
  return (
    <div className={styles.root} data-slot="page-header">
      <div className={styles.text}>
        <h1
          className={styles.title}
          id={titleId}
          style={
            displayFamily === undefined
              ? undefined
              : { fontFamily: displayFamily, fontWeight: displayWeight }
          }
        >
          {title}
        </h1>
        {help === undefined ? (
          sentenceNode
        ) : (
          <div className={styles.summaryRow}>
            {sentenceNode}
            <HelpPopover label={helpLabel}>{help}</HelpPopover>
          </div>
        )}
      </div>
      {actions === undefined ? null : <div className={styles.actions}>{actions}</div>}
    </div>
  );
}
