import {
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import type { ReactElement, ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import type { ApiError } from "../../../api/index.js";
import {
  EmptyStateWithNext,
  ErrorState,
  LoadingState,
  PageTemplate,
  StatusPill,
  Timestamp,
  type StatusTone,
} from "../../../design-system";
import { NoAccessState, NotEnabledState } from "../shared/states";
import { ADMIN_NOTIFICATIONS_ROUTE } from "../../admin/notifications/paths";
import { entityHref } from "../../catalog/paths";
import { actionIntentHref, auditHref, interactionHref, violationHref } from "../policy/paths";
import { useGovernanceTrail } from "./data";
import { GOVPOLICY_VIOLATIONS_ROUTE } from "../policy/paths";
import { GOVERNANCE_TRAIL_VIOLATION_PARAM } from "./paths";
import { STRINGS } from "./strings";
import type { GovernanceTrail, TrailStep, TrailStepStatus } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  list: {
    listStyleType: "none",
    margin: 0,
    padding: 0,
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalS,
  },
  step: {
    display: "grid",
    gridTemplateColumns: "auto 1fr",
    columnGap: tokens.spacingHorizontalM,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalM,
    borderRadius: tokens.borderRadiusMedium,
    borderLeftWidth: "4px",
    borderLeftStyle: "solid",
    backgroundColor: tokens.colorNeutralBackground2,
  },
  present: { borderLeftColor: tokens.colorStatusSuccessBorder1 },
  failed: {
    borderLeftColor: tokens.colorStatusDangerBorder1,
    borderLeftStyle: "double",
    borderLeftWidth: "6px",
  },
  missing: {
    borderLeftColor: tokens.colorNeutralStroke1,
    borderLeftStyle: "dashed",
    backgroundColor: tokens.colorNeutralBackground1,
  },
  glyph: {
    fontSize: tokens.fontSizeBase400,
    fontWeight: tokens.fontWeightBold,
    minWidth: "1.5rem",
    textAlign: "center",
  },
  head: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalS,
  },
  name: { fontWeight: tokens.fontWeightSemibold },
  meta: {
    display: "grid",
    gridTemplateColumns: "max-content 1fr",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalXXS,
    margin: 0,
    fontSize: tokens.fontSizeBase200,
  },
  term: { color: tokens.colorNeutralForeground2 },
  def: { margin: 0, overflowWrap: "anywhere" },
  inline: {
    listStyleType: "none",
    margin: 0,
    padding: 0,
    display: "flex",
    flexWrap: "wrap",
    columnGap: tokens.spacingHorizontalM,
  },
  link: { color: tokens.colorBrandForegroundLink },
  mono: { fontFamily: tokens.fontFamilyMonospace },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
});

const TONE: Record<TrailStepStatus, StatusTone> = {
  present: "success",
  missing: "neutral",
  failed: "danger",
};

interface SourceRef {
  readonly text: string;
  readonly href: string | null;
}

/** Source objects of one step. Only ids that have a page are linked; the rest stay as text. */
export function sourceRefs(step: TrailStep, trail: GovernanceTrail): readonly SourceRef[] {
  const domain = trail.domain_id;
  const intent = (id: string): SourceRef => ({ text: id, href: actionIntentHref(id) });
  const violation = (id: string): SourceRef => ({
    text: id,
    href: violationHref(domain, trail.violation_id),
  });
  switch (step.step) {
    case "registered":
      return step.refs.map((id) => ({ text: id, href: entityHref(id) }));
    case "approved":
    case "fix_proposed":
    case "fix_verified":
      return step.refs.map(intent);
    case "captured":
    case "classified":
      return step.refs.map((id) => ({ text: id, href: interactionHref(domain, id) }));
    case "violation_opened":
      return step.refs.map(violation);
    case "notified":
      return step.refs.map((id) => ({ text: id, href: `/${ADMIN_NOTIFICATIONS_ROUTE}` }));
    case "fix_approved":
      return step.refs.map((id, i) =>
        i === 0 ? intent(id) : { text: STRINGS.decision(id), href: null },
      );
    case "violation_resolved":
      return step.refs.map((id, i) => (i === 0 ? violation(id) : intent(id)));
  }
}

function StepRow({
  step,
  trail,
}: {
  readonly step: TrailStep;
  readonly trail: GovernanceTrail;
}): ReactElement {
  const styles = useStyles();
  const refs = sourceRefs(step, trail);
  return (
    <li
      className={`${styles.step} ${styles[step.status]}`}
      data-testid="trail-step"
      data-step={step.step}
      data-status={step.status}
    >
      <span className={styles.glyph} aria-hidden="true">
        {STRINGS.statusGlyph[step.status]}
      </span>
      <div className={styles.stack}>
        <div className={styles.head}>
          <span className={styles.name}>{STRINGS.stepName[step.step]}</span>
          <StatusPill label={STRINGS.statusLabel[step.status]} tone={TONE[step.status]} />
        </div>
        <dl className={styles.meta}>
          <dt className={styles.term}>{STRINGS.at}</dt>
          <dd className={styles.def}>
            {step.at === null ? STRINGS.timeNone : <Timestamp value={step.at} />}
          </dd>
          <dt className={styles.term}>{STRINGS.actor}</dt>
          <dd className={styles.def}>{step.actor ?? STRINGS.actorNone}</dd>
          <dt className={styles.term}>{STRINGS.sources}</dt>
          <dd className={styles.def}>
            {refs.length === 0 ? (
              STRINGS.sourcesNone
            ) : (
              <ul className={styles.inline} aria-label={STRINGS.sources}>
                {refs.map((r) => (
                  <li key={`${r.text}`}>
                    {r.href === null ? (
                      <span className={styles.mono} data-slot="entity-id">
                        {r.text}
                      </span>
                    ) : (
                      <Link to={r.href} className={`${styles.link} ${styles.mono}`}>
                        <span data-slot="entity-id">{r.text}</span>
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </dd>
          <dt className={styles.term}>{STRINGS.auditRecords}</dt>
          <dd className={styles.def}>
            {step.audit_ids.length === 0 ? (
              STRINGS.sourcesNone
            ) : (
              <>
                <span className={styles.mono} data-slot="entity-id">
                  {step.audit_ids.join(", ")}
                </span>{" "}
                <Link to={auditHref(trail.domain_id)} className={styles.link}>
                  {STRINGS.openAuditLog}
                </Link>
              </>
            )}
          </dd>
        </dl>
      </div>
    </li>
  );
}

function Banners({ trail }: { readonly trail: GovernanceTrail }): ReactElement {
  const styles = useStyles();
  const missing = trail.steps.filter((s) => s.status === "missing").length;
  const failed = trail.steps.filter((s) => s.status === "failed").length;
  return (
    <div className={styles.stack}>
      {trail.complete ? (
        <MessageBar intent="success" role="status" data-testid="trail-complete">
          <MessageBarBody>
            <MessageBarTitle>{STRINGS.completeTitle}</MessageBarTitle>
            {STRINGS.completeBody}
          </MessageBarBody>
        </MessageBar>
      ) : (
        <MessageBar intent="warning" role="status" data-testid="trail-incomplete">
          <MessageBarBody>
            <MessageBarTitle>{STRINGS.incompleteTitle}</MessageBarTitle>
            {STRINGS.incompleteBody(missing, failed)}
          </MessageBarBody>
        </MessageBar>
      )}
      {trail.chain_verified ? (
        <MessageBar intent="success" role="status" data-testid="trail-chain-verified">
          <MessageBarBody>
            <MessageBarTitle>{STRINGS.chainVerifiedTitle}</MessageBarTitle>
            {STRINGS.chainVerifiedBody}
          </MessageBarBody>
        </MessageBar>
      ) : (
        <MessageBar intent="error" role="alert" data-testid="trail-chain-unverified">
          <MessageBarBody>
            <MessageBarTitle>{STRINGS.chainUnverifiedTitle}</MessageBarTitle>
            {STRINGS.chainUnverifiedBody}
          </MessageBarBody>
        </MessageBar>
      )}
      {trail.truncated ? (
        <MessageBar intent="warning" role="status" data-testid="trail-truncated">
          <MessageBarBody>
            <MessageBarTitle>{STRINGS.truncatedTitle}</MessageBarTitle>
            {STRINGS.truncatedBody}
          </MessageBarBody>
        </MessageBar>
      ) : null}
    </div>
  );
}

function TrailBody({ trail }: { readonly trail: GovernanceTrail }): ReactElement {
  const styles = useStyles();
  return (
    <div className={styles.stack}>
      <p className={styles.muted}>
        {STRINGS.violationLabel}:{" "}
        <span className={styles.mono} data-slot="entity-id">
          {trail.violation_id}
        </span>
        . {STRINGS.domainLabel}:{" "}
        <span className={styles.mono} data-slot="entity-id">
          {trail.domain_id}
        </span>
        .
      </p>
      <Banners trail={trail} />
      <ol className={styles.list} aria-label={STRINGS.stepsLabel} data-testid="trail-steps">
        {trail.steps.map((s) => (
          <StepRow key={s.step} step={s} trail={trail} />
        ))}
      </ol>
    </div>
  );
}

/** One state per failure the route documents: 403, 404, 422, 503; anything else is generic. */
export function TrailProblem({
  error,
  onRetry,
}: {
  readonly error: ApiError;
  readonly onRetry?: () => void;
}): ReactElement {
  const reference = error.correlationId === "" ? "" : ` ${STRINGS.reference(error.correlationId)}`;
  switch (error.status) {
    case 403:
      return (
        <NoAccessState what={STRINGS.forbiddenWorkspace} correlationId={error.correlationId} />
      );
    case 404:
      return (
        <ErrorState
          tone="warning"
          title={STRINGS.notFoundTitle}
          message={`${STRINGS.notFoundBody}${reference}`}
          testId="trail-not-found"
        />
      );
    case 422:
      return (
        <ErrorState
          tone="warning"
          title={STRINGS.invalidTitle}
          message={`${STRINGS.invalidBody}${reference}`}
          testId="trail-invalid"
        />
      );
    case 503:
      return (
        <NotEnabledState
          what="The governance plane"
          testId="trail-unavailable"
          detail={`${STRINGS.unavailableBody}${reference}`}
        />
      );
    default:
      return (
        <ErrorState
          title={STRINGS.failedTitle}
          message={reference === "" ? undefined : reference.trim()}
          testId="trail-error"
          {...(onRetry === undefined ? {} : { onRetry })}
        />
      );
  }
}

/**
 * Read-only trail of one violation (`?violation_id=`). Nothing is filled in: a step the API
 * reports as missing renders as missing, and the page never asks for interaction content.
 */
export function TrailPage(): ReactElement {
  const [params] = useSearchParams();
  const violationId = (params.get(GOVERNANCE_TRAIL_VIOLATION_PARAM) ?? "").trim();
  const query = useGovernanceTrail({ violationId }, violationId !== "");

  let body: ReactNode;
  if (violationId === "") {
    body = (
      <EmptyStateWithNext
        title={STRINGS.emptyTitle}
        description={STRINGS.emptyBody}
        next={{ label: STRINGS.emptyNext, to: `/${GOVPOLICY_VIOLATIONS_ROUTE}` }}
        testId="trail-empty"
      />
    );
  } else if (query.isPending) {
    body = <LoadingState label={STRINGS.loading} rows={4} />;
  } else if (query.isError) {
    body = <TrailProblem error={query.error} onRetry={() => void query.refetch()} />;
  } else {
    body = <TrailBody trail={query.data} />;
  }

  return (
    <PageTemplate
      title={STRINGS.pageTitle}
      summary={STRINGS.pageDescription}
      help={STRINGS.pageHelp}
      data-testid="trail-page"
      busy={violationId !== "" && query.isPending}
    >
      {body}
    </PageTemplate>
  );
}
