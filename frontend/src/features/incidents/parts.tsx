import { MessageBar, MessageBarBody } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { ForbiddenError, type ApiError } from "../../api/index.js";
import { ErrorState, StatusPill, type StatusTone } from "../../design-system";
import { NoAccessState, NotEnabledState } from "../governance/shared/states";
import { SEVERITY_LABELS, STATUS_LABELS, STRINGS, labelOf, personLabel } from "./strings";

export function statusTone(status: string): StatusTone {
  if (status === "open") return "danger";
  if (status === "acknowledged" || status === "mitigated") return "warning";
  if (status === "resolved" || status === "closed") return "success";
  return "neutral";
}

export function severityTone(severity: string): StatusTone {
  if (severity === "critical" || severity === "high") return "danger";
  if (severity === "medium") return "warning";
  return "info";
}

/** Status as a word in a pill: never colour alone. */
export function StatusText({ status }: { readonly status: string }): ReactElement {
  return <StatusPill label={labelOf(STATUS_LABELS, status)} tone={statusTone(status)} />;
}

export function SeverityText({ severity }: { readonly severity: string }): ReactElement {
  return <StatusPill label={labelOf(SEVERITY_LABELS, severity)} tone={severityTone(severity)} />;
}

export function Person({ id }: { readonly id: string | null }): ReactElement {
  if (id === null) return <span>{STRINGS.unassigned}</span>;
  return <span title={id}>{personLabel(id)}</span>;
}

/** One state for a failed read: 403 is "No access", an unconfigured service is "Not enabled". */
export function IncidentProblem({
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
  if (error.problem?.reason === "incidents_unconfigured") {
    return <NotEnabledState what={STRINGS.notEnabled} testId="incidents-off" />;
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
