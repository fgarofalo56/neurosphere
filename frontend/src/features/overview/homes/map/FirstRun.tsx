import { makeStyles, mergeClasses, shorthands, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link } from "react-router";
import { AdminActionLink } from "../../../source-status";
import { CONNECTORS_HREF } from "../../../source-status/strings";
import type { SourceStatusEntry } from "../../../source-status/types";
import { FIRST_RUN_STEPS, MAP_HOME_STRINGS as S } from "./strings";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    rowGap: tokens.spacingVerticalM,
    boxSizing: "border-box",
    maxWidth: "560px",
    marginInline: "auto",
    marginBlock: tokens.spacingVerticalXXL,
    padding: tokens.spacingHorizontalXXL,
    textAlign: "center",
    backgroundColor: tokens.colorNeutralBackground1,
    border: `${tokens.strokeWidthThin} dashed ${tokens.colorNeutralStroke1}`,
    borderRadius: tokens.borderRadiusXLarge,
  },
  title: { margin: 0, fontSize: tokens.fontSizeHero700, fontWeight: tokens.fontWeightSemibold },
  summary: { margin: 0, color: tokens.colorNeutralForeground2 },
  progress: { margin: 0, fontWeight: tokens.fontWeightSemibold },
  steps: {
    listStyle: "none",
    margin: 0,
    padding: 0,
    paddingBlockStart: tokens.spacingVerticalM,
    borderTop: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))",
    gap: tokens.spacingHorizontalM,
    textAlign: "start",
    counterReset: "first-run",
  },
  step: {
    counterIncrement: "first-run",
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalXXS,
    fontSize: tokens.fontSizeBase200,
    color: tokens.colorNeutralForeground2,
    "::before": {
      content: "counter(first-run)",
      display: "grid",
      placeItems: "center",
      width: "24px",
      height: "24px",
      borderRadius: tokens.borderRadiusCircular,
      border: `${tokens.strokeWidthThick} solid ${tokens.colorNeutralStroke1}`,
      fontWeight: tokens.fontWeightBold,
      marginBlockEnd: tokens.spacingVerticalXS,
    },
  },
  stepNow: {
    color: tokens.colorNeutralForeground1,
    "::before": {
      backgroundColor: tokens.colorBrandBackground,
      borderTopColor: tokens.colorBrandBackground,
      borderRightColor: tokens.colorBrandBackground,
      borderBottomColor: tokens.colorBrandBackground,
      borderLeftColor: tokens.colorBrandBackground,
      color: tokens.colorNeutralForegroundOnBrand,
    },
  },
  stepDone: { "::before": { ...shorthands.borderColor(tokens.colorStatusSuccessBorder1) } },
  stepTitle: { fontWeight: tokens.fontWeightSemibold, color: tokens.colorNeutralForeground1 },
  actions: {
    display: "flex",
    flexWrap: "wrap",
    justifyContent: "center",
    gap: tokens.spacingHorizontalM,
  },
  primary: {
    display: "inline-flex",
    alignItems: "center",
    minHeight: "32px",
    boxSizing: "border-box",
    paddingInline: tokens.spacingHorizontalL,
    borderRadius: tokens.borderRadiusMedium,
    backgroundColor: tokens.colorBrandBackground,
    color: tokens.colorNeutralForegroundOnBrand,
    fontWeight: tokens.fontWeightSemibold,
    textDecorationLine: "none",
    ":hover": { backgroundColor: tokens.colorBrandBackgroundHover },
  },
});

export interface FirstRunProps {
  readonly sources: readonly SourceStatusEntry[];
  readonly connected: number;
  readonly isAdmin: boolean;
}

/**
 * The first-run state of the Map home: shown instead of an empty canvas while zero or one source
 * is connected. Numbered steps, the progress words ("0 of 4 sources connected") and one primary
 * action that opens the Connectors page (a sentence for people who cannot connect a source).
 */
export function FirstRun({ sources, connected, isAdmin }: FirstRunProps): ReactElement {
  const styles = useStyles();
  const state = new Map(sources.map((entry) => [entry.source, entry.state]));
  const isDone = (source: (typeof FIRST_RUN_STEPS)[number]["source"]): boolean => {
    const s = state.get(source);
    return s === "connected" || s === "connected_no_data";
  };
  const firstOpen = FIRST_RUN_STEPS.findIndex((step) => !isDone(step.source));
  return (
    <section className={styles.root} aria-labelledby="map-first-run-title" data-testid="first-run">
      <h1 id="map-first-run-title" className={styles.title}>
        {S.firstRun.title}
      </h1>
      <p className={styles.summary}>{S.firstRun.summary}</p>
      <p className={styles.progress} data-testid="first-run-progress">
        {S.firstRun.progress(connected, sources.length)}
      </p>
      <div className={styles.actions}>
        {isAdmin ? (
          <Link to={CONNECTORS_HREF} className={styles.primary}>
            {S.firstRun.connectFoundry}
          </Link>
        ) : (
          <AdminActionLink href={CONNECTORS_HREF} label={S.firstRun.connectFoundry} />
        )}
      </div>
      <ol className={styles.steps} aria-label={S.firstRun.stepsLabel}>
        {FIRST_RUN_STEPS.map((step, index) => {
          const done = isDone(step.source);
          return (
            <li
              key={step.source}
              className={mergeClasses(
                styles.step,
                index === firstOpen && styles.stepNow,
                done && styles.stepDone,
              )}
              data-done={done ? "true" : undefined}
            >
              <span className={styles.stepTitle}>{step.title}</span>
              <span>{done ? S.firstRun.done : step.effect}</span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
