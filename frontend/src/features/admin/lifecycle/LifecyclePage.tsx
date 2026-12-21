import type { ReactElement } from "react";
import { LoadingState, PageTemplate } from "../../../design-system";
import { QueryErrorState } from "../shared/AdminStates";
import { HoldsPanel } from "./HoldsPanel";
import { useLifecycleStatus } from "./hooks";
import { ModeBanner } from "./ModeBanner";
import { RequestsPanel } from "./RequestsPanel";
import { ResidencyCard } from "./ResidencyCard";
import { LIFECYCLE_STRINGS as S } from "./strings";

function LifecycleBody(): ReactElement {
  const status = useLifecycleStatus();
  if (status.isError) {
    return <QueryErrorState error={status.error} onRetry={() => void status.refetch()} />;
  }
  if (status.isPending) {
    return (
      <div aria-busy="true" data-testid="loading-state">
        <LoadingState label={S.loading} rows={3} />
      </div>
    );
  }
  const current = status.data.data;
  return (
    <>
      <ModeBanner status={current} />
      <HoldsPanel />
      <RequestsPanel mode={current.mode} />
      <ResidencyCard />
    </>
  );
}

export function LifecyclePage(): ReactElement {
  return (
    <PageTemplate title={S.title} summary={S.summary} help={S.help}>
      <LifecycleBody />
    </PageTemplate>
  );
}
