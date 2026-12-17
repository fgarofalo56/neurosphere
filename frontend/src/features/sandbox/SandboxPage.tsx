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
import { useIsAdmin } from "../source-status/hooks";
import { CONNECTORS_HREF, STRINGS as SOURCE_STRINGS } from "../source-status/strings";
import { useSandboxStatus } from "./hooks";
import { SandboxToggle } from "./SandboxToggle";
import { STRINGS } from "./strings";

const NO_PARAMS: Record<string, never> = {};

function kindLabel(kind: string): string {
  return kind in STRINGS.kinds ? STRINGS.kinds[kind as keyof typeof STRINGS.kinds] : kind;
}

export function SandboxPage(): ReactElement {
  const query = useSandboxStatus(NO_PARAMS);
  // Connecting a real source is an administrator's page: anyone else is told to ask one.
  const isAdmin = useIsAdmin();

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
  if (data.available === false) {
    // A deployment without a sandbox: a stated state, with no switch and no retry.
    const notSeeded = data.unavailable_reason === "sandbox_not_seeded";
    return (
      <PageTemplate
        title={STRINGS.pageTitle}
        summary={STRINGS.pageDescription}
        help={STRINGS.pageHelp}
      >
        <div data-testid="sandbox-not-available">
          <EmptyStateWithNext
            title={notSeeded ? STRINGS.notSeeded : STRINGS.notInDeployment}
            description={notSeeded ? STRINGS.notSeededDetail : STRINGS.notInDeploymentDetail}
            next={{ label: STRINGS.notInDeploymentNext, to: "/" }}
          />
        </div>
      </PageTemplate>
    );
  }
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
          isAdmin ? (
            <EmptyStateWithNext
              title="The sandbox holds no documents"
              next={{ label: "Connect a real source instead", to: CONNECTORS_HREF }}
            />
          ) : (
            <EmptyStateWithNext
              title="The sandbox holds no documents"
              nextText={SOURCE_STRINGS.askAdmin}
            />
          )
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
