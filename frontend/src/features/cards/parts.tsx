import { MessageBar, MessageBarBody } from "@fluentui/react-components";
import type { ReactElement, ReactNode } from "react";
import { ForbiddenError, type ApiError } from "../../api/index.js";
import { EmptyStateWithNext, ErrorState } from "../../design-system";
import { NoAccessState, NotEnabledState } from "../governance/shared/states";
import { STRINGS } from "./strings";

/** The page rule: a canonical id is visible only inside a `data-slot="entity-id"` element. */
const CANONICAL = /\b[a-z][a-z0-9-]*:[a-z0-9][\w.-]*:[a-z0-9][\w.-]*:[\w./:+-]+/gi;

export function EntityId({ id }: { readonly id: string }): ReactElement {
  return (
    <span data-slot="entity-id" style={{ fontFamily: "monospace", overflowWrap: "anywhere" }}>
      {id}
    </span>
  );
}

/** Text with every canonical id wrapped in its slot. */
export function WithIds({ text }: { readonly text: string }): ReactElement {
  const parts: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(CANONICAL)) {
    const at = match.index;
    if (at > last) parts.push(text.slice(last, at));
    parts.push(<EntityId key={at} id={match[0]} />);
    last = at + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return <span>{parts}</span>;
}

/** One state for a failed read: 403 is "No access", an unconfigured component is "Not enabled". */
export function CardProblem({
  error,
  title,
  onRetry,
}: {
  readonly error: ApiError;
  readonly title: string;
  readonly onRetry?: () => void;
}): ReactElement {
  if (error instanceof ForbiddenError) {
    return <NoAccessState what={STRINGS.noAccess} correlationId={error.correlationId} />;
  }
  const reason = error.problem?.reason;
  if (error.status === 503 && typeof reason === "string") {
    return <NotEnabledState what={STRINGS.notEnabled} testId="cards-off" detail={`(${reason})`} />;
  }
  if (error.status === 404) {
    return (
      <EmptyStateWithNext
        testId="card-not-found"
        title={STRINGS.notFound}
        nextText={STRINGS.subjectNext}
      />
    );
  }
  const reference = error.correlationId !== "" ? ` (reference ${error.correlationId})` : "";
  return (
    <ErrorState
      testId="error-state"
      title={title}
      message={`${error.message}${reference}`}
      {...(onRetry === undefined ? {} : { onRetry })}
    />
  );
}

/** A failed write, in a message bar next to the form that sent it. */
export function WriteError({ error }: { readonly error: ApiError | null }): ReactElement | null {
  if (error === null) return null;
  const reason = error.problem?.reason;
  return (
    <MessageBar intent="error" data-testid="write-error">
      <MessageBarBody>
        {error.message}
        {reason === undefined || reason === null ? "" : ` (${reason})`}
      </MessageBarBody>
    </MessageBar>
  );
}
