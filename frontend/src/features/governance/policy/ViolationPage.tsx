import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link, useSearchParams } from "react-router";
import { useSelectedDomain } from "../../../app/domain";
import {
  EmptyStateWithNext,
  EntityName,
  LoadingState,
  PageTemplate,
  StatusPill,
  Timestamp,
} from "../../../design-system";
import { ExceptionRequestDialog } from "./ExceptionRequestDialog";
import { flattenCursorPages, useExceptions, useViolation } from "./data";
import {
  GOVPOLICY_VIOLATION_PARAM,
  evidenceHref,
  policyHref,
  reviewItemHref,
  violationsHref,
} from "./paths";
import {
  EVIDENCE_KIND_LABELS,
  EXCEPTION_STATUS_LABELS,
  RULE_KIND_LABELS,
  SEVERITY_LABELS,
  SHARED_STRINGS,
  UNKNOWN,
  countText,
  labelOf,
  violationPhrase,
} from "./strings";
import type { EvidenceItem, PolicyViolation } from "./types";
import { VIOLATION_LINKS, type ViolationLinkProvider } from "./violationLinks";
import { VIOLATION_STRINGS } from "./violationStrings";
import { PolicyLoadError, severityTone, violationTone } from "./ViolationsPage";

const S = VIOLATION_STRINGS.detail;

const useStyles = makeStyles({
  section: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  heading: { margin: 0, fontSize: tokens.fontSizeBase400, fontWeight: tokens.fontWeightSemibold },
  muted: { margin: 0, color: tokens.colorNeutralForeground2 },
  facts: {
    display: "grid",
    gridTemplateColumns: "max-content 1fr",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
    "& dd": { margin: 0, overflowWrap: "anywhere" },
  },
  link: {
    color: tokens.colorBrandForegroundLink,
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
});

function text(value: string | null | undefined): string {
  return value === null || value === undefined || value === "" ? UNKNOWN : value;
}

function EvidenceRow({
  domainId,
  item,
}: {
  readonly domainId: string;
  readonly item: EvidenceItem;
}): ReactElement {
  const styles = useStyles();
  const kind = item.evidence_kind as string;
  const href = evidenceHref(domainId, kind, item.ref);
  const label = labelOf(EVIDENCE_KIND_LABELS, kind);
  return (
    <li data-testid="evidence-item" data-evidence-kind={kind}>
      {href === null ? (
        <>
          {label}: <code data-slot="entity-id">{item.ref}</code>
        </>
      ) : kind === "audit_record" ? (
        <>
          {label}: <code data-slot="entity-id">{item.ref}</code> (
          <Link to={href} className={styles.link}>
            Open the audit log
          </Link>
          )
        </>
      ) : (
        <>
          {label}:{" "}
          <Link to={href} className={styles.link}>
            <span data-slot="entity-id">{item.ref}</span>
          </Link>
        </>
      )}{" "}
      <span className={styles.muted}>
        (<Timestamp value={item.observed_at} />)
      </span>
    </li>
  );
}

function Exceptions({
  domainId,
  violationId,
}: {
  readonly domainId: string;
  readonly violationId: string;
}): ReactElement {
  const styles = useStyles();
  const query = useExceptions(domainId, { violationId });
  if (query.isError) return <PolicyLoadError error={query.error} />;
  if (query.isPending) return <LoadingState label={SHARED_STRINGS.loading} rows={2} />;
  const items = flattenCursorPages(query.data);
  if (items.length === 0) {
    return (
      <div data-testid="no-exceptions">
        <EmptyStateWithNext title={S.noExceptions} nextText={S.noExceptionsNext} />
      </div>
    );
  }
  return (
    <ul aria-label={S.exceptions} data-testid="exception-list">
      {items.map((e) => (
        <li key={e.exception.exception_id} data-testid="exception-item">
          <StatusPill
            label={labelOf(EXCEPTION_STATUS_LABELS, e.exception.status)}
            tone={e.exception.status === "approved" ? "success" : "neutral"}
          />{" "}
          {e.exception.review_item_id !== null && e.exception.review_item_id !== undefined ? (
            <Link to={reviewItemHref(e.exception.review_item_id)} className={styles.link}>
              {S.reviewItem} <span data-slot="entity-id">{e.exception.review_item_id}</span>
            </Link>
          ) : (
            `${S.reviewItem}: ${UNKNOWN}`
          )}
        </li>
      ))}
    </ul>
  );
}

function Detail({
  domainId,
  violation,
  links,
}: {
  readonly domainId: string;
  readonly violation: PolicyViolation;
  readonly links: readonly ViolationLinkProvider[];
}): ReactElement {
  const styles = useStyles();
  const related = links.map((provider) =>
    provider({ domainId, violationId: violation.violation_id }),
  );
  return (
    <div className={styles.section} data-testid="violation-detail">
      <dl className={styles.facts}>
        <dt>{S.subject}</dt>
        <dd>
          {violation.subject?.canonical_id === undefined ||
          violation.subject.canonical_id === "" ? (
            UNKNOWN
          ) : (
            <EntityName id={violation.subject.canonical_id} kind={violation.subject.entity_type} />
          )}
        </dd>
        <dt>{S.rule}</dt>
        <dd>
          {text(violation.rule_id)} ({labelOf(RULE_KIND_LABELS, violation.rule_kind)})
        </dd>
        <dt>{S.policy}</dt>
        <dd>
          <Link to={policyHref(domainId, violation.policy_id)} className={styles.link}>
            {violation.policy_id}
          </Link>
        </dd>
        <dt>{S.status}</dt>
        <dd>
          <StatusPill
            label={violationPhrase(violation.status)}
            tone={violationTone(violation.status)}
          />
        </dd>
        <dt>{S.severity}</dt>
        <dd>
          <StatusPill
            label={labelOf(SEVERITY_LABELS, violation.severity)}
            tone={severityTone(violation.severity)}
          />
        </dd>
        <dt>{S.firstSeen}</dt>
        <dd>
          <Timestamp value={violation.first_seen_at} />
        </dd>
        <dt>{S.lastSeen}</dt>
        <dd>
          <Timestamp value={violation.last_seen_at} />
        </dd>
        <dt>{S.occurrences}</dt>
        <dd data-testid="occurrence-count">{countText(violation.occurrence_count)}</dd>
      </dl>

      <section className={styles.section} aria-labelledby="evidence-heading">
        <h2 id="evidence-heading" className={styles.heading}>
          {S.evidence}
        </h2>
        <p className={styles.muted}>{S.evidenceMetadata}</p>
        {(violation.evidence ?? []).length === 0 ? (
          <p className={styles.muted}>{S.noEvidence}</p>
        ) : (
          <ul aria-label={S.evidence}>
            {(violation.evidence ?? []).map((item) => (
              <EvidenceRow
                key={`${item.evidence_kind}:${item.ref}`}
                domainId={domainId}
                item={item}
              />
            ))}
          </ul>
        )}
      </section>

      <section className={styles.section} aria-labelledby="exceptions-heading">
        <h2 id="exceptions-heading" className={styles.heading}>
          {S.exceptions}
        </h2>
        <Exceptions domainId={domainId} violationId={violation.violation_id} />
        {violation.status === "open" ? (
          <div>
            <ExceptionRequestDialog domainId={domainId} violationId={violation.violation_id} />
          </div>
        ) : null}
      </section>

      {related.length > 0 ? (
        <section className={styles.section} aria-labelledby="related-heading">
          <h2 id="related-heading" className={styles.heading}>
            {S.related}
          </h2>
          <ul aria-label={S.related} data-testid="related-links">
            {related.map((link) => (
              <li key={link.href}>
                <Link to={link.href} className={styles.link}>
                  {link.label}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

export interface ViolationPageProps {
  /** Test seam; defaults to the `VIOLATION_LINKS` slot PRP-109 appends to. */
  readonly links?: readonly ViolationLinkProvider[] | undefined;
}

export function ViolationPage({ links = VIOLATION_LINKS }: ViolationPageProps): ReactElement {
  const { domainId } = useSelectedDomain();
  const [params] = useSearchParams();
  const violationId = params.get(GOVPOLICY_VIOLATION_PARAM) ?? "";
  const enabled = domainId !== "" && violationId !== "";
  return (
    <PageTemplate title={S.title} summary={S.description}>
      {!enabled ? (
        <div data-testid="violation-required">
          <EmptyStateWithNext
            title={S.idRequired}
            next={{ label: S.idNext, to: violationsHref(domainId) }}
          />
        </div>
      ) : (
        <ViolationBody domainId={domainId} violationId={violationId} links={links} />
      )}
    </PageTemplate>
  );
}

function ViolationBody({
  domainId,
  violationId,
  links,
}: {
  readonly domainId: string;
  readonly violationId: string;
  readonly links: readonly ViolationLinkProvider[];
}): ReactElement {
  const query = useViolation({ domainId, violationId });
  if (query.isError) {
    return query.error.status === 404 ? (
      <div data-testid="violation-not-found">
        <EmptyStateWithNext
          title={S.notFound}
          next={{ label: S.notFoundNext, to: violationsHref(domainId) }}
        />
      </div>
    ) : (
      <PolicyLoadError error={query.error} />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="violation-loading">
        <LoadingState label={SHARED_STRINGS.loading} rows={4} />
      </div>
    );
  }
  return <Detail domainId={domainId} violation={query.data.violation} links={links} />;
}
