import { MessageBar, MessageBarBody } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { LIFECYCLE_STRINGS as S } from "./strings";
import type { LifecycleStatus } from "./types";

/**
 * The persistent worker-mode banner. It says what the mode means in words, so an admin never
 * thinks a request deleted data while the worker is in dry run mode. Presentational.
 */
export function ModeBanner({ status }: { readonly status: LifecycleStatus }): ReactElement {
  const dry = status.mode === "dry_run";
  return (
    <div data-testid="lifecycle-mode" data-mode={status.mode}>
      <MessageBar intent={dry ? "info" : "warning"} layout="multiline">
        <MessageBarBody data-testid="mode-banner">
          {dry ? S.banner.dryRun : S.banner.execute}
        </MessageBarBody>
      </MessageBar>
      <ul data-testid="lifecycle-status-facts">
        <li data-testid="status-policy">
          {status.policy_status === "set"
            ? S.banner.policySet(status.policy_version)
            : S.banner.policyUnset}
        </li>
        <li data-testid="status-queue">{S.banner.queue(status.queue_depth)}</li>
        <li data-testid="status-holds">{S.banner.holds(status.active_holds)}</li>
      </ul>
    </div>
  );
}
