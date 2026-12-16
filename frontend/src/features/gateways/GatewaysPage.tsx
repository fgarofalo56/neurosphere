import type { ReactElement } from "react";
import { useSelectedDomain } from "../../app/domain";
import { EmptyStateWithNext, LoadingState, PageTemplate } from "../../design-system";
import { EmergencyBanner, QueryErrorState } from "../actions/components";
import { NoDataEmptyState } from "../source-status";
import { GatewayModePanel } from "./GatewayModePanel";
import { useGateways } from "./hooks";
import { STRINGS } from "./strings";

function Body({ domainId }: { readonly domainId: string }): ReactElement {
  const query = useGateways({ domainId });
  if (query.isError) {
    return (
      <QueryErrorState
        error={query.error}
        onRetry={() => {
          void query.refetch();
        }}
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true" data-testid="loading-state">
        <LoadingState label={STRINGS.loading} rows={4} />
      </div>
    );
  }
  if (query.data.items.length === 0) {
    return (
      <div data-testid="empty-state">
        <NoDataEmptyState
          what={STRINGS.empty}
          sources={["apim_gateway"]}
          adminHref="/admin/gateways"
          adminLabel="Register a gateway in Admin Gateways"
        />
      </div>
    );
  }
  return (
    <>
      {query.data.items.map((gateway) => (
        <GatewayModePanel key={gateway.id} domainId={domainId} gateway={gateway} />
      ))}
    </>
  );
}

/** Registered gateways of the selected domain with the audited observe/manage switch. */
export function GatewaysPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  return (
    <PageTemplate title={STRINGS.title} summary={STRINGS.description} help={STRINGS.help}>
      <EmergencyBanner />
      {domainId === "" ? (
        <div data-testid="domain-required">
          <EmptyStateWithNext title={STRINGS.domainRequired} nextText={STRINGS.domainNext} />
        </div>
      ) : (
        <Body key={domainId} domainId={domainId} />
      )}
    </PageTemplate>
  );
}
