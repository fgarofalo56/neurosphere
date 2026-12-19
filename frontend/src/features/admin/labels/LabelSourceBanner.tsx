import type { ReactElement } from "react";
import { StatusPill, type StatusTone } from "../../../design-system";
import { useSelectedDomain } from "../../../app/domain";
import { useLabelStatus } from "./hooks";
import {
  BANNER_STRINGS as S,
  LIMITATION_TEXT,
  STATE_LABEL,
  reasonText,
  systemName,
} from "./strings";
import type { LabelCoverage, LabelState, SystemStatus } from "./types";

const TONE: Readonly<Record<LabelState, StatusTone>> = {
  connected: "success",
  partial: "warning",
  not_connected: "neutral",
};

function SystemRow({ row }: { readonly row: SystemStatus }): ReactElement {
  const reason = reasonText(row.reason);
  return (
    <li data-testid="label-banner-system" data-system={row.system}>
      <strong>{systemName(row.system)}</strong>{" "}
      <StatusPill label={STATE_LABEL[row.state]} tone={TONE[row.state]} />
      {row.state === "not_connected" && reason === null ? null : <> {reason}</>}
      {row.state === "not_connected" ? null : (
        <> {S.matched(row.assets_matched, row.assets_in_scope)}.</>
      )}
      {row.unmapped_labels > 0 ? <> {S.unmapped(row.unmapped_labels)}.</> : null}
      {row.last_success === null ? null : (
        <>
          {" "}
          <time dateTime={row.last_success}>{S.lastRead(row.last_success)}</time>.
        </>
      )}
      {row.limitations.map((key) => (
        <span key={key} data-testid="label-banner-limit">
          {" "}
          {LIMITATION_TEXT[key] ?? key}
        </span>
      ))}
      {row.end_of_support === null ? null : (
        <span data-testid="label-banner-retiring"> End of support: {row.end_of_support}.</span>
      )}
    </li>
  );
}

/**
 * Says how far customer labels reach: connected, partly connected or not connected, per system,
 * with Purview shown as retiring. Presentational: pass the coverage a route already returned (the
 * access query carries it), or use `LabelStatusBanner` to read the selected domain's status. It
 * never claims the data is classified correctly.
 */
export function LabelSourceBanner({
  coverage,
}: {
  readonly coverage: LabelCoverage | null | undefined;
}): ReactElement {
  if (coverage === null || coverage === undefined) {
    return (
      <section aria-label={S.regionName} data-testid="label-banner" data-state="not_connected">
        <p data-testid="label-banner-summary">{S.summary("not_connected")}</p>
      </section>
    );
  }
  return (
    <section aria-label={S.regionName} data-testid="label-banner" data-state={coverage.state}>
      <p data-testid="label-banner-summary">
        <StatusPill label={STATE_LABEL[coverage.state]} tone={TONE[coverage.state]} />{" "}
        {S.summary(coverage.state)}
      </p>
      <ul>
        {coverage.systems.map((row) => (
          <SystemRow key={row.system} row={row} />
        ))}
      </ul>
      <p data-testid="label-banner-caveat">{S.caveat}</p>
    </section>
  );
}

/**
 * The banner for one domain, read from the status route: the selected domain, or `domain` when a
 * screen already knows it (an entity page shows the entity's own domain).
 */
export function LabelStatusBanner({ domain }: { readonly domain?: string }): ReactElement | null {
  const selected = useSelectedDomain();
  const domainId = domain ?? selected.domainId;
  const query = useLabelStatus(domainId);
  if (domainId === "") return null;
  if (query.isError) {
    return (
      <p data-testid="label-banner-unavailable" role="status">
        {S.unavailable}
      </p>
    );
  }
  if (query.isPending) return <p aria-busy="true">{S.loading}</p>;
  return <LabelSourceBanner coverage={query.data.data} />;
}
