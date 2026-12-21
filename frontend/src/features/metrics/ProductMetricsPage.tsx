import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { ForbiddenError } from "../../api/index.js";
import { useDerivedAccess } from "../../app/derivedAccess";
import { useSelectedDomain } from "../../app/domain";
import { EmptyStateWithNext, ErrorState, LoadingState, PageTemplate } from "../../design-system";
import { NoAccessState } from "../governance/shared/states";
import { useCustomerMetrics, useDomainMetrics } from "./data";
import { MeasurementBlockCard } from "./MeasurementBlockCard";
import { METRICS_STRINGS as S } from "./strings";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
  heading: { margin: 0, fontSize: tokens.fontSizeBase400, fontWeight: tokens.fontWeightSemibold },
});

function DomainSection({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const query = useDomainMetrics({ domainId });
  if (query.isError) {
    const error = query.error;
    if (error instanceof ForbiddenError) {
      return <NoAccessState what={S.workspace} correlationId={error.correlationId} />;
    }
    return (
      <div data-testid="error-state">
        <ErrorState
          title={S.failedTitle}
          message={`${S.failedBody}${error.correlationId !== "" ? ` (reference ${error.correlationId})` : ""}`}
          onRetry={() => void query.refetch()}
        />
      </div>
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={S.loading} rows={4} />
      </div>
    );
  }
  return (
    <div className={styles.stack} data-testid="metrics-domain">
      {query.data.blocks.map((b) => (
        <MeasurementBlockCard key={b.key} block={b} />
      ))}
    </div>
  );
}

function CustomerSection(): ReactElement {
  const styles = useStyles();
  const query = useCustomerMetrics({});
  if (query.isError) {
    if (query.error instanceof ForbiddenError) {
      return (
        <p className={styles.muted} data-testid="customer-needs-admin">
          {S.customerNeedsAdmin}
        </p>
      );
    }
    return (
      <div data-testid="error-state">
        <ErrorState
          title={S.failedTitle}
          message={S.failedBody}
          onRetry={() => void query.refetch()}
        />
      </div>
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={S.loading} rows={3} />
      </div>
    );
  }
  return (
    <div className={styles.stack} data-testid="metrics-customer">
      <p className={styles.muted}>{S.minGroup(query.data.min_group)}</p>
      {query.data.blocks.map((b) => (
        <MeasurementBlockCard key={b.key} block={b} />
      ))}
    </div>
  );
}

export function ProductMetricsPage(): ReactElement {
  const styles = useStyles();
  const { domainId } = useSelectedDomain();
  const access = useDerivedAccess();
  return (
    <PageTemplate
      title={S.pageTitle}
      summary={S.pageSummary}
      help={<p>{S.help}</p>}
      helpLabel={S.helpLabel}
    >
      {domainId === "" ? (
        <div data-testid="domain-required">
          <EmptyStateWithNext
            title={S.domainRequiredTitle}
            description={S.domainRequired}
            next={{ label: S.domainRequiredNext, to: "/" }}
          />
        </div>
      ) : (
        <div className={styles.stack}>
          <h2 className={styles.heading}>{S.sections.domain}</h2>
          <DomainSection domainId={domainId} />
        </div>
      )}
      <div className={styles.stack}>
        <h2 className={styles.heading}>{S.sections.customer}</h2>
        {access.permissions.has("config.manage") ? (
          <CustomerSection />
        ) : (
          <p className={styles.muted} data-testid="customer-needs-admin">
            {S.customerNeedsAdmin}
          </p>
        )}
      </div>
    </PageTemplate>
  );
}
