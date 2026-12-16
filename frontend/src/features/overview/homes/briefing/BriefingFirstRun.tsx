import { Link, makeStyles, mergeClasses, shorthands, tokens } from "@fluentui/react-components";
import type { CSSProperties, ReactElement } from "react";
import { StatusPill, useUiLayout } from "../../../../design-system";
import { useIsAdmin } from "../../../source-status/hooks";
import { CONNECTORS_HREF, STRINGS as SOURCE_STRINGS } from "../../../source-status/strings";
import type { SourceKey, SourceStatusEntry } from "../../../source-status/types";
import { firstRunHeadline, progressText } from "./briefing-sentences";
import { LinkButton } from "./LinkButton";
import { BRIEFING_STRINGS } from "./strings";

/**
 * The first-run state (zero or one source connected): numbered steps, progress and ONE primary
 * button, matching docs/design/prp-142/shots/b-firstrun.png in structure. Every button is a link
 * to the Connectors page; nothing here writes.
 */

export interface FirstRunStep {
  readonly id: string;
  readonly title: string;
  readonly body: string;
  /** The sources this step connects. */
  readonly sources: readonly SourceKey[];
  readonly button: string;
}

export const FIRST_RUN_STEPS: readonly FirstRunStep[] = [
  {
    id: "foundry",
    title: "Connect Azure AI Foundry",
    body: "Finds your agents, model deployments and evaluations. About two minutes.",
    sources: ["foundry"],
    button: "Connect Foundry",
  },
  {
    id: "billing",
    title: "Add cost and billing",
    body: "Puts a price on every agent and model, day by day.",
    sources: ["billing"],
    button: "Add cost and billing",
  },
  {
    id: "gateway",
    title: "Add API Management and Azure Monitor",
    body: "Shows traffic, speed and agents nobody registered.",
    sources: ["apim_gateway", "azure_monitor_telemetry"],
    button: "Add gateway and monitor",
  },
];

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    rowGap: tokens.spacingVerticalL,
    paddingBlock: tokens.spacingVerticalXXL,
    textAlign: "center",
  },
  kicker: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase300, margin: 0 },
  headline: {
    margin: 0,
    maxWidth: "720px",
    fontSize: tokens.fontSizeHero800,
    lineHeight: tokens.lineHeightHero800,
  },
  lead: {
    margin: 0,
    maxWidth: "560px",
    color: tokens.colorNeutralForeground2,
    fontSize: tokens.fontSizeBase400,
    lineHeight: tokens.lineHeightBase400,
  },
  progress: { display: "flex", flexDirection: "column", alignItems: "center", rowGap: "8px" },
  segments: { display: "flex", columnGap: "6px" },
  segment: {
    width: "56px",
    height: "4px",
    borderRadius: tokens.borderRadiusSmall,
    backgroundColor: tokens.colorNeutralStroke1,
  },
  segmentDone: { backgroundColor: tokens.colorBrandBackground },
  progressText: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase300 },
  steps: {
    listStyleType: "none",
    margin: 0,
    padding: 0,
    width: "100%",
    maxWidth: "760px",
    textAlign: "start",
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusXLarge,
    backgroundColor: tokens.colorNeutralBackground1,
  },
  step: {
    display: "flex",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalM,
    padding: tokens.spacingHorizontalL,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    ":last-child": { borderBottomStyle: "none" },
  },
  number: {
    flexShrink: 0,
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    width: "36px",
    height: "36px",
    borderRadius: "50%",
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke1}`,
    fontWeight: tokens.fontWeightSemibold,
  },
  numberActive: {
    backgroundColor: tokens.colorBrandBackground,
    color: tokens.colorNeutralForegroundOnBrand,
    ...shorthands.borderColor(tokens.colorBrandBackground),
  },
  stepText: { display: "flex", flexDirection: "column", rowGap: "2px", flexGrow: 1, minWidth: 0 },
  stepTitle: { fontWeight: tokens.fontWeightSemibold, fontSize: tokens.fontSizeBase400 },
  stepBody: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase300 },
  stepAside: {
    flexShrink: 0,
    color: tokens.colorNeutralForeground2,
    fontSize: tokens.fontSizeBase300,
  },
  colleague: { margin: 0, color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase300 },
});

function sourceConnected(entries: readonly SourceStatusEntry[], key: SourceKey): boolean {
  const entry = entries.find((e) => e.source === key);
  return entry !== undefined && entry.state !== "not_connected";
}

/** Steps with their completion, in order; the first incomplete step is the active one. */
export function stepsProgress(
  entries: readonly SourceStatusEntry[],
): readonly { readonly step: FirstRunStep; readonly done: boolean }[] {
  return FIRST_RUN_STEPS.map((step) => ({
    step,
    done: step.sources.every((key) => sourceConnected(entries, key)),
  }));
}

function mailtoHref(): string {
  const body = FIRST_RUN_STEPS.map((s, i) => `${String(i + 1)}. ${s.title}: ${s.body}`).join("\n");
  return `mailto:?subject=${encodeURIComponent(BRIEFING_STRINGS.firstRun.mailSubject)}&body=${encodeURIComponent(body)}`;
}

export function BriefingFirstRun({
  entries,
  connected,
  total,
}: {
  readonly entries: readonly SourceStatusEntry[];
  readonly connected: number;
  readonly total: number;
}): ReactElement {
  const styles = useStyles();
  const layout = useUiLayout();
  // Connecting a source is an administrator's job: anyone else is told to ask one, not sent to a
  // page they cannot open.
  const isAdmin = useIsAdmin();
  const display: CSSProperties = {
    fontFamily: layout.typography.displayFamily,
    fontWeight: layout.typography.displayWeight,
  };
  const progress = stepsProgress(entries);
  const activeIndex = progress.findIndex((p) => !p.done);
  const copy = BRIEFING_STRINGS.firstRun;
  return (
    <section className={styles.root} data-testid="briefing-first-run">
      <p className={styles.kicker}>{copy.kicker}</p>
      <h1 className={styles.headline} style={display}>
        {firstRunHeadline(connected)}
      </h1>
      <p className={styles.lead}>{copy.lead}</p>
      <div className={styles.progress}>
        <div className={styles.segments} aria-hidden="true">
          {Array.from({ length: total }, (_, i) => (
            <span
              key={i}
              className={mergeClasses(styles.segment, i < connected && styles.segmentDone)}
            />
          ))}
        </div>
        <span className={styles.progressText} data-testid="first-run-progress">
          {progressText(connected, total)}
        </span>
      </div>
      <ol className={styles.steps} aria-label={copy.stepsLabel}>
        {progress.map(({ step, done }, index) => {
          const active = index === activeIndex;
          return (
            <li key={step.id} className={styles.step} data-testid={`first-run-step-${step.id}`}>
              <span
                className={mergeClasses(styles.number, active && styles.numberActive)}
                aria-hidden="true"
              >
                {index + 1}
              </span>
              <span className={styles.stepText}>
                <span className={styles.stepTitle}>{step.title}</span>
                <span className={styles.stepBody}>{step.body}</span>
              </span>
              <span className={styles.stepAside}>
                {done ? (
                  <StatusPill tone="success" label={copy.connected} />
                ) : active ? (
                  isAdmin ? (
                    <LinkButton to={CONNECTORS_HREF} appearance="primary">
                      {step.button}
                    </LinkButton>
                  ) : (
                    <span data-testid="first-run-ask-admin">{SOURCE_STRINGS.askAdmin}</span>
                  )
                ) : index === activeIndex + 1 ? (
                  copy.next
                ) : (
                  copy.later
                )}
              </span>
            </li>
          );
        })}
      </ol>
      <p className={styles.colleague}>
        {copy.notAdmin} <Link href={mailtoHref()}>{copy.colleague}</Link>
      </p>
    </section>
  );
}
