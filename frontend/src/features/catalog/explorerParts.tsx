import { Link } from "react-router";
import type { ReactElement } from "react";
import { CapabilityUnavailableError, ForbiddenError, type ApiError } from "../../api/index.js";
import { domainLabel, useSelectedDomain } from "../../app/domain";
import {
  EmptyStateWithNext,
  EntityName,
  ErrorState,
  StatusPill,
  humanizeId,
  type StatusTone,
} from "../../design-system";
import { CATALOG_ENTITY_ROUTE } from "./paths";
import type { LifecycleName } from "./explorerTypes";

const LIFECYCLE_TONE: Readonly<Record<LifecycleName, StatusTone>> = {
  draft: "info",
  active: "success",
  deprecated: "warning",
  retired: "neutral",
};

export function LifecyclePill({ value }: { readonly value: LifecycleName }): ReactElement {
  return <StatusPill label={value} tone={LIFECYCLE_TONE[value]} />;
}

/**
 * `/catalog/entity?entity_id=` link; the id goes through URLSearchParams (encoded once). The link
 * text is a readable name: the given one, else one derived from the id, never the raw id.
 */
export function EntityLink({
  id,
  children,
}: {
  readonly id: string;
  readonly children?: string;
}): ReactElement {
  const params = new URLSearchParams({ entity_id: id });
  return (
    <Link to={`/${CATALOG_ENTITY_ROUTE}?${params.toString()}`}>
      {children !== undefined && children.trim() !== "" && children !== id
        ? children
        : humanizeId(id)}
    </Link>
  );
}

const REF_ROW = { display: "inline-flex", alignItems: "flex-start", columnGap: 8 } as const;

/** An entity by name (id secondary, with a copy control) and a link to its page. */
export function EntityRef({
  id,
  name,
  kind,
}: {
  readonly id: string;
  readonly name?: string | null | undefined;
  readonly kind?: string | undefined;
}): ReactElement {
  const trimmed = name === undefined || name === null ? "" : name.trim();
  const label = trimmed === "" || trimmed === id ? humanizeId(id) : trimmed;
  const params = new URLSearchParams({ entity_id: id });
  return (
    <span style={REF_ROW}>
      <EntityName name={label} id={id} kind={kind} />
      <Link
        to={`/${CATALOG_ENTITY_ROUTE}?${params.toString()}`}
        aria-label={`Open ${label}`}
        style={{ minHeight: 24, padding: "4px 0", whiteSpace: "nowrap", flexShrink: 0 }}
      >
        Open
      </Link>
    </span>
  );
}

/** A domain by its name; its id is secondary. */
export function DomainRef({ id }: { readonly id: string }): ReactElement {
  const { domains } = useSelectedDomain();
  const entry = domains.find((d) => d.domain_id === id);
  return (
    <EntityName name={entry === undefined ? undefined : domainLabel(entry)} id={id} kind="domain" />
  );
}

/** An id with no name of its own (an edge, a plan): monospace, marked as an id. */
export function IdText({
  id,
  testId,
}: {
  readonly id: string;
  readonly testId?: string;
}): ReactElement {
  return (
    <code data-slot="entity-id" data-testid={testId}>
      {id}
    </code>
  );
}

/** Edge ids contain ":" and may contain "/": always encoded. */
export function edgeHref(edgeId: string): string {
  return `/catalog/edge?edge_id=${encodeURIComponent(edgeId)}`;
}

/** A relationship by a readable label (id secondary, with a copy control) and a link to its page. */
export function EdgeRef({
  id,
  label,
}: {
  readonly id: string;
  readonly label: string;
}): ReactElement {
  return (
    <span style={REF_ROW}>
      <EntityName name={label} id={id} kind="relationship" />
      <Link
        to={edgeHref(id)}
        aria-label={`Open ${label} relationship`}
        style={{ minHeight: 24, padding: "4px 0", whiteSpace: "nowrap", flexShrink: 0 }}
      >
        Open
      </Link>
    </span>
  );
}

export function mapHref(domainId: string): string {
  return `/map?domain_id=${encodeURIComponent(domainId)}`;
}

/** Where an administrator switches a component on. */
export const ADMIN_SYSTEM_HREF = "/admin/system";

/** The designed "No access" state for a 403 (the API decides; the page only reports it). */
export function NoAccessState({
  correlationId,
}: {
  readonly correlationId?: string | undefined;
}): ReactElement {
  return (
    <ErrorState
      tone="warning"
      title="No access"
      testId="forbidden-state"
      message={
        <>
          The service declined this request for the catalog. If you need access, ask your
          administrator.
          {correlationId !== undefined && correlationId !== ""
            ? ` Reference: ${correlationId}.`
            : ""}
        </>
      }
    />
  );
}

/** A switched-off component (503): "Not enabled" with the admin page that turns it on. */
export function NotEnabledState({ what }: { readonly what: string }): ReactElement {
  return (
    <EmptyStateWithNext
      title="Not enabled"
      description={`${what} is not switched on for this deployment.`}
      next={{ label: "Open system settings", to: ADMIN_SYSTEM_HREF }}
      testId="not-enabled-state"
    />
  );
}

/** A 403 shows "No access", a switched-off component "Not enabled", anything else a retry. */
export function QueryProblem({
  error,
  title,
  onRetry,
}: {
  readonly error: ApiError;
  readonly title: string;
  readonly onRetry: () => void;
}): ReactElement {
  if (error instanceof ForbiddenError) {
    return <NoAccessState correlationId={error.correlationId} />;
  }
  const reason = error.problem?.reason;
  if (
    error instanceof CapabilityUnavailableError ||
    (typeof reason === "string" && reason.endsWith("_unconfigured"))
  ) {
    return <NotEnabledState what="The catalog" />;
  }
  return (
    <ErrorState
      title={title}
      message={error.correlationId === "" ? undefined : `Reference: ${error.correlationId}`}
      onRetry={onRetry}
      testId="query-error"
    />
  );
}

/** Saves one JSON document through a temporary link (no data leaves the browser). */
export function downloadJson(fileName: string, data: unknown): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  anchor.click();
  URL.revokeObjectURL(url);
}
