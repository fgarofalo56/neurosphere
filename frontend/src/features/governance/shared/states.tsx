import type { ReactElement } from "react";
import { EmptyStateWithNext, ErrorState } from "../../../design-system";
import { ADMIN_SYSTEM_ROUTE } from "../../admin/shared/adminPaths";

/**
 * PRP-142 item 10: the two designed states every governance page shows for a refused read.
 * `No access` is the 403 state (the API is the only enforcement point; the copy reports what the
 * service said). `Not enabled` is a switched-off component (a 503 `capability_unavailable`), with
 * a link to the admin page that turns it on. Neither is ever called "unavailable" or "unknown".
 */

export interface NoAccessStateProps {
  /** What the user may not read, in words: "the audit log", "governance policy". */
  readonly what: string;
  readonly correlationId?: string | undefined;
}

export function NoAccessState({ what, correlationId }: NoAccessStateProps): ReactElement {
  const reference =
    correlationId !== undefined && correlationId !== "" ? ` Reference: ${correlationId}.` : "";
  return (
    <ErrorState
      tone="warning"
      title="No access"
      testId="forbidden-state"
      message={`You do not have access to ${what}. Ask your administrator for access.${reference}`}
    />
  );
}

export interface NotEnabledStateProps {
  /** The component that is switched off, in words: "The policy engine". */
  readonly what: string;
  readonly testId?: string;
  /** Extra words after the explanation, for example the server's reason. */
  readonly detail?: string;
  /** The admin route that turns it on. Defaults to the System page. */
  readonly to?: string;
  /** Words on the link. */
  readonly nextLabel?: string;
}

export function NotEnabledState({
  what,
  testId,
  detail,
  to = `/${ADMIN_SYSTEM_ROUTE}`,
  nextLabel = "Open System settings to turn it on",
}: NotEnabledStateProps): ReactElement {
  return (
    <EmptyStateWithNext
      title="Not enabled"
      description={`${what} is switched off in this deployment, so there is nothing to show here yet.${
        detail === undefined ? "" : ` ${detail}`
      }`}
      next={{ label: nextLabel, to }}
      {...(testId === undefined ? {} : { testId })}
    />
  );
}
