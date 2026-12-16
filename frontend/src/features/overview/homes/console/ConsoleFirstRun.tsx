import { makeStyles, mergeClasses, shorthands, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link } from "react-router";
import { Panel } from "../../../../design-system";
import type { SourceStatusEntry } from "../../../source-status/types";
import { firstRunSteps, progressText, type FirstRunStep } from "./consoleData";

const useStyles = makeStyles({
  progress: {
    margin: 0,
    fontSize: tokens.fontSizeBase300,
    fontWeight: tokens.fontWeightSemibold,
    color: tokens.colorNeutralForeground2,
  },
  steps: {
    listStyleType: "none",
    margin: 0,
    padding: 0,
    display: "flex",
    flexDirection: "column",
  },
  step: {
    display: "flex",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalM,
    paddingBlock: tokens.spacingVerticalS,
    borderTop: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  number: {
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    flexShrink: 0,
    width: "24px",
    height: "24px",
    borderRadius: "50%",
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke1}`,
    fontSize: tokens.fontSizeBase200,
    fontWeight: tokens.fontWeightSemibold,
  },
  numberActive: {
    backgroundColor: tokens.colorBrandBackground,
    color: tokens.colorNeutralForegroundOnBrand,
    ...shorthands.borderColor(tokens.colorBrandBackground),
  },
  text: { display: "flex", flexDirection: "column", flexGrow: 1, minWidth: 0 },
  title: { fontWeight: tokens.fontWeightSemibold },
  detail: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  tag: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  link: {
    display: "inline-block",
    minHeight: "24px",
    paddingBlock: "4px",
    paddingInline: tokens.spacingHorizontalM,
    borderRadius: tokens.borderRadiusMedium,
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke1}`,
    textDecorationLine: "none",
    whiteSpace: "nowrap",
  },
  linkPrimary: {
    backgroundColor: tokens.colorBrandBackground,
    color: tokens.colorNeutralForegroundOnBrand,
    ...shorthands.borderColor(tokens.colorBrandBackground),
  },
});

const STATUS_WORDS: Readonly<Record<FirstRunStep["status"], string>> = {
  done: "Done",
  active: "Next",
  later: "After the step before",
  optional: "Optional",
};

function Step({ step }: { readonly step: FirstRunStep }): ReactElement {
  const styles = useStyles();
  const active = step.status === "active";
  return (
    <li className={styles.step} data-step={step.number} data-status={step.status}>
      <span
        className={mergeClasses(styles.number, active && styles.numberActive)}
        aria-hidden="true"
      >
        {step.number}
      </span>
      <span className={styles.text}>
        <span className={styles.title}>{step.title}</span>
        <span className={styles.detail}>{step.detail}</span>
      </span>
      {step.status === "done" || step.status === "later" || step.action === undefined ? (
        <span className={styles.tag}>{STATUS_WORDS[step.status]}</span>
      ) : (
        <Link
          to={step.action.to}
          className={mergeClasses(styles.link, active && styles.linkPrimary)}
        >
          {step.action.label}
        </Link>
      )}
    </li>
  );
}

/**
 * The first-run state, shown instead of empty charts when zero or one source is connected:
 * numbered steps, the progress line and one primary action. Every action links to an existing
 * page.
 */
export function ConsoleFirstRun({
  sources,
}: {
  readonly sources: readonly SourceStatusEntry[];
}): ReactElement {
  const styles = useStyles();
  const steps = firstRunSteps(sources);
  return (
    <Panel title="Connect your first source" testId="console-first-run">
      <p className={styles.progress} data-testid="first-run-progress">
        {progressText(sources)}
      </p>
      <ol className={styles.steps} aria-label="First steps">
        {steps.map((step) => (
          <Step key={step.number} step={step} />
        ))}
      </ol>
    </Panel>
  );
}
