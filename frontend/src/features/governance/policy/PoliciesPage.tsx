import { Button, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link } from "react-router";
import { useSelectedDomain } from "../../../app/domain";
import { ForbiddenError, type ApiError } from "../../../api/index.js";
import {
  DataTable,
  EmptyStateWithNext,
  ErrorState,
  LoadingState,
  PageTemplate,
  StatusPill,
  type DataTableColumn,
  type StatusTone,
} from "../../../design-system";
import { NoAccessState, NotEnabledState } from "../shared/states";
import { flattenCursorPages, usePolicies } from "./data";
import { policyEditHref, policyHref } from "./paths";
import { policyHeadline } from "./policy-sentence";
import { POLICY_STRINGS } from "./policyStrings";
import {
  MODE_LABELS,
  POLICY_STATUS_LABELS,
  RULE_KIND_LABELS,
  SEVERITY_LABELS,
  countText,
  labelOf,
} from "./strings";
import type { PolicyView } from "./types";

const S = POLICY_STRINGS.list;

/** The reason the server gives when the policy engine is not enabled (a 503 in the client). */
export const ENGINE_OFF_REASON = "capability_unavailable";

const useStyles = makeStyles({
  section: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
  actions: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalS },
  policyCell: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalXXS },
  secondary: {
    color: tokens.colorNeutralForeground2,
    fontSize: tokens.fontSizeBase200,
    overflowWrap: "anywhere",
  },
});

export function statusTone(status: string | undefined): StatusTone {
  if (status === "published") return "success";
  if (status === "draft") return "info";
  return "neutral";
}

/**
 * One state for a failed read. A 403 is the forbidden state, a 503 `capability_unavailable` is a
 * stated deployment state (the engine is off), anything else is a load error with a reference.
 */
export function PolicyProblem({
  error,
  what,
  onRetry,
}: {
  readonly error: ApiError;
  readonly what: string;
  readonly onRetry?: () => void;
}): ReactElement {
  if (error instanceof ForbiddenError) {
    return <NoAccessState what="governance policy" correlationId={error.correlationId} />;
  }
  if (
    error.problem?.reason === ENGINE_OFF_REASON ||
    error.problem?.code === ENGINE_OFF_REASON ||
    error.code === "capability_unavailable"
  ) {
    return (
      <div data-testid="engine-off">
        <NotEnabledState what="The governance policy engine" />
      </div>
    );
  }
  const reference = error.correlationId !== "" ? ` (reference ${error.correlationId})` : "";
  return (
    <ErrorState
      testId="error-state"
      title={what}
      message={`${error.message}${reference}`}
      {...(onRetry === undefined ? {} : { onRetry })}
    />
  );
}

/** The technical rule kinds of a policy, secondary to its sentence ("Rule kind: Residency."). */
function ruleKindsText(rules: PolicyView["policy"]["rules"] | undefined): string {
  const kinds = Array.isArray(rules)
    ? [...new Set(rules.map((r) => labelOf(RULE_KIND_LABELS, r.kind)))]
    : [];
  return kinds.length === 0 ? "" : `${S.ruleKind} ${kinds.join(", ")}.`;
}

function PolicyList({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const query = usePolicies(domainId);
  if (query.isError) {
    return (
      <PolicyProblem error={query.error} what={S.loadFailed} onRetry={() => void query.refetch()} />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="policies-loading">
        <LoadingState label="Loading" rows={4} />
      </div>
    );
  }
  const items = flattenCursorPages(query.data);
  const columns: readonly DataTableColumn<PolicyView>[] = [
    {
      key: "policy",
      header: S.columns.policy,
      minWidth: "220px",
      render: (v) => (
        <div className={styles.policyCell}>
          <Link to={policyHref(domainId, v.policy.policy_id)} className={styles.link}>
            {v.policy.display_name || v.policy.policy_id}
          </Link>
          <span data-testid="policy-sentence">
            {policyHeadline(Array.isArray(v.policy.rules) ? v.policy.rules : [], {
              name: v.policy.display_name,
            })}
          </span>
          <span className={styles.secondary}>
            {ruleKindsText(v.policy.rules)} {S.technical}{" "}
            <span data-slot="entity-id">{v.policy.policy_id}</span>
          </span>
        </div>
      ),
    },
    {
      key: "status",
      header: S.columns.status,
      render: (v) => (
        <StatusPill
          label={labelOf(POLICY_STATUS_LABELS, v.policy.status)}
          tone={statusTone(v.policy.status)}
        />
      ),
    },
    { key: "mode", header: S.columns.mode, render: (v) => labelOf(MODE_LABELS, v.policy.mode) },
    {
      key: "severity",
      header: S.columns.severity,
      render: (v) => labelOf(SEVERITY_LABELS, v.policy.severity),
    },
    {
      key: "rules",
      header: S.columns.rules,
      render: (v) => countText(Array.isArray(v.policy.rules) ? v.policy.rules.length : undefined),
    },
    {
      key: "version",
      header: S.columns.version,
      render: (v) => S.versionText(v.policy.policy_version),
    },
  ];
  return (
    <section className={styles.section} aria-label={S.tableLabel}>
      {items.length === 0 ? (
        <div data-testid="empty-state">
          <EmptyStateWithNext
            title={S.empty}
            next={{ label: S.newPolicy, to: policyEditHref(domainId) }}
          />
        </div>
      ) : (
        <DataTable
          label={S.tableLabel}
          columns={columns}
          rows={items}
          getRowId={(v) => v.policy.policy_id}
          getRowProps={() => ({ "data-testid": "policy-row" })}
        />
      )}
      {query.hasNextPage ? (
        <div>
          <Button onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>
            {S.loadMore}
          </Button>
        </div>
      ) : null}
    </section>
  );
}

export function PoliciesPage(): ReactElement {
  const styles = useStyles();
  const { domainId } = useSelectedDomain();
  return (
    <PageTemplate
      title={S.title}
      summary={S.description}
      actions={
        domainId === "" ? undefined : (
          <div className={styles.actions}>
            <Link to={policyEditHref(domainId)} className={styles.link}>
              {S.newPolicy}
            </Link>
          </div>
        )
      }
    >
      {domainId === "" ? (
        <div data-testid="domain-required">
          <EmptyStateWithNext title={S.domainRequired} nextText={S.domainNext} />
        </div>
      ) : (
        <PolicyList key={domainId} domainId={domainId} />
      )}
    </PageTemplate>
  );
}
