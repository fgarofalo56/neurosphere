import { MessageBar, MessageBarBody } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { ForbiddenError, type ApiError } from "../../api/index.js";
import { ErrorState } from "../../design-system";
import { NoAccessState, NotEnabledState } from "../governance/shared/states";
import { STRINGS, personLabel, recordedText } from "./strings";
import type { DeterminationView } from "./types";

/** One state for a failed read: 403 is "No access", an unconfigured register is "Not enabled". */
export function RiskProblem({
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
  if (error.problem?.reason === "risk_register_unconfigured") {
    return <NotEnabledState what={STRINGS.notEnabled} testId="risk-off" />;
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

/** The recorded tier with who and when; never a tier on its own. */
export function RecordedTier({
  determination,
}: {
  readonly determination: DeterminationView | null;
}): ReactElement {
  if (determination === null) return <span data-testid="recorded-tier">{STRINGS.noTier}</span>;
  return (
    <span data-testid="recorded-tier" title={determination.determined_by}>
      {recordedText(determination.tier, determination.determined_by, determination.determined_at)}
    </span>
  );
}

export function Person({ id }: { readonly id: string }): ReactElement {
  return <span title={id}>{personLabel(id)}</span>;
}
