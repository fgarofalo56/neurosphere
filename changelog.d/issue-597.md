### Fixed
- The Microsoft 365 Copilot connector sends the usage period in quotes. Without them Graph answered 400 and no usage report was stored (#597).
- A connector run that fails because a dependency is unavailable is retried after 30 seconds, doubling, up to five times, instead of waiting the full interval (#734).
- A `managed_identity` credential may omit the client id, and the workload's system-assigned identity is then used (on AKS, the pod's workload identity). The hosted workers have only that identity (#733).
- A connector edge is ended only by the config that wrote it, a run state with no run time shows as stale, and the runner writes statuses and flushes events under its lease (#538).
- A failed billing export read reports `source_access_denied` only for a 401 or 403, and a run-status write is abandoned after 10 seconds (#371).
- The shadow-AI rule reads only its own reports of the window, so other connectors no longer crowd them out (#621). Only an active catalog entity marks an application as sanctioned, a truncated sign-in day is stored as unknown, and skipped days are reported as `retention_gap` (#624).
- An Entra application whose catalog entry is draft, deprecated or retired now raises a shadow-AI finding. Make the entry active or add the application to the approved list to stop it (#624).
- A Microsoft 365 audit window over the blob or page cap is read again in shorter slices before it is recorded as a gap. The slices use only requests the run has left, and hours older than the lookback are reported as `retention_gap` (#600).
- An Anthropic API key that belongs to a person, or has no known owner, is listed by its key id, not its name (#619).
