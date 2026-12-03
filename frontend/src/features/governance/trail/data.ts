import { createQueryHook } from "../../../api/index.js";
import { GOVERNANCE_TRAIL_VIOLATION_PARAM, governanceTrailPath } from "./paths";
import type { GovernanceTrail } from "./types";

/** The trail of one violation; the caller only enables it once an id is in the query string. */
export const useGovernanceTrail = createQueryHook<{ violationId: string }, GovernanceTrail>({
  key: "governance-trail",
  fetcher: (client, params, signal) =>
    client.get<GovernanceTrail>(
      governanceTrailPath(),
      { [GOVERNANCE_TRAIL_VIOLATION_PARAM]: params.violationId },
      signal,
    ),
});
