import { MessageBar, MessageBarBody } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { ForbiddenError, type ApiError } from "../../api/index.js";
import { ErrorState, StatusPill, type StatusTone } from "../../design-system";
import { NoAccessState, NotEnabledState } from "../governance/shared/states";
import { CAMPAIGN_STATUS_LABELS, STATUS_LABELS, STRINGS, labelOf } from "./strings";

export function statusTone(status: string): StatusTone {
  if (status === "overdue") return "danger";
  if (status === "pending") return "warning";
  if (status === "attested" || status === "active") return "success";
  if (status === "draft") return "info";
  return "neutral";
}

/** Status as a word in a pill: never colour alone. */
export function StatusText({ status }: { readonly status: string }): ReactElement {
  const label = labelOf({ ...CAMPAIGN_STATUS_LABELS, ...STATUS_LABELS }, status);
  return <StatusPill label={label} tone={statusTone(status)} />;
}

/** One state for a failed read: 403 is "No access", an unconfigured service is "Not enabled". */
export function AttestationProblem({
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
  if (error.problem?.reason === "attestation_unconfigured") {
    return <NotEnabledState what={STRINGS.notEnabled} testId="attestation-off" />;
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

/** A failed write, in a message bar next to the control that sent it. */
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
