import type { ReactElement } from "react";
import { domainLabel, useSelectedDomain } from "../../app/domain";
import { EntityName, ErrorState } from "../../design-system";

/** An id with no name of its own (an edge, an evidence record): monospace, marked as an id. */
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

/** A domain by its name; its id is secondary. */
export function DomainRef({ id }: { readonly id: string }): ReactElement {
  const { domains } = useSelectedDomain();
  const entry = domains.find((d) => d.domain_id === id);
  return (
    <EntityName name={entry === undefined ? undefined : domainLabel(entry)} id={id} kind="domain" />
  );
}

/** An entity at the end of an edge: a readable name derived from its id, the id secondary. */
export function EndpointRef({
  id,
  kind,
}: {
  readonly id: string;
  readonly kind: string;
}): ReactElement {
  return <EntityName id={id} kind={kind} />;
}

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
          The service declined this request for relationship curation. If you need access, ask your
          administrator.
          {correlationId !== undefined && correlationId !== ""
            ? ` Reference: ${correlationId}.`
            : ""}
        </>
      }
    />
  );
}
