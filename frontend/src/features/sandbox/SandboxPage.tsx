import { Button } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { ForbiddenError } from "../../api/index.js";
import {
  DataTable,
  EmptyStateWithNext,
  ErrorState,
  formatNumber,
  KpiCard,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
} from "../../design-system";
import { useSandboxStatus } from "./hooks";
import { SandboxToggle } from "./SandboxToggle";
import { STRINGS } from "./strings";

const NO_PARAMS: Record<string, never> = {};

function kindLabel(kind: string): string {
  return kind in STRINGS.kinds ? STRINGS.kinds[kind as keyof typeof STRINGS.kinds] : kind;
}

export function SandboxPage(): ReactElement {
  const query = useSandboxStatus(NO_PARAMS);

  if (query.isError) {
    const forbidden = query.error instanceof ForbiddenError;
    return (
      <PageTemplate
        title={STRINGS.pageTitle}
        summary={STRINGS.pageDescription}
        help={STRINGS.pageHelp}
        actions={<SandboxToggle />}
      >
        <ErrorState
          tone="warning"
          title={forbidden ? STRINGS.forbidden : STRINGS.unavailable}
          testId="sandbox-error"
          action={
            forbidden ? undefined : (
              <Button onClick={() => void query.refetch()}>{STRINGS.retry}</Button>
            )
          }
          message={forbidden ? STRINGS.forbiddenDetail : STRINGS.unavailableDetail}
        />
      </PageTemplate>
    );
  }

  if (query.isPending) {
    return (
      <PageTemplate
        title={STRINGS.pageTitle}
        summary={STRINGS.pageDescription}
        help={STRINGS.pageHelp}
        actions={<SandboxToggle />}
        busy
      >
        <LoadingState label={STRINGS.loading} rows={4} />
      </PageTemplate>
    );
  }

  const data = query.data;
  const entries = Object.entries(data.counts);
  return (
    <PageTemplate
      title={STRINGS.pageTitle}
      summary={STRINGS.pageDescription}
      help={STRINGS.pageHelp}
      actions={<SandboxToggle />}
      kpis={
        <>
          <KpiCard
            label={STRINGS.total}
            value={<span data-testid="sandbox-total">{formatNumber(data.total)}</span>}
          />
          <KpiCard label={STRINGS.relations} value={formatNumber(data.relations)} />
        </>
      }
      layout="split"
    >
      <Panel title={STRINGS.environment}>
        <dl data-testid="sandbox-flags">
          <dt>{STRINGS.environment}</dt>
          <dd>{data.environment}</dd>
          <dt>{STRINGS.synthetic}</dt>
          <dd>{data.synthetic ? <StatusPill label={STRINGS.yes} tone="success" /> : ""}</dd>
        </dl>
      </Panel>
      <Panel title={STRINGS.pageTitle}>
        {entries.length === 0 ? (
          <EmptyStateWithNext
            title="The sandbox holds no documents"
            next={{ label: "Connect a real source instead", to: "/admin/sources/connectors" }}
          />
        ) : (
          <DataTable
            label={STRINGS.pageTitle}
            rows={entries}
            getRowId={([kind]) => kind}
            getRowProps={() => ({ "data-testid": "sandbox-row" })}
            columns={[
              { key: "kind", header: STRINGS.headers.kind, render: ([kind]) => kindLabel(kind) },
              {
                key: "count",
                header: STRINGS.headers.count,
                render: ([, count]) => formatNumber(count),
              },
            ]}
          />
        )}
      </Panel>
    </PageTemplate>
  );
}
