### Fixed
- The assistant no longer ends a turn as denied when the model puts a tool's own query fields at the wrong level: it is told what the tool accepts and may try again within the turn budget. Invented arguments and scope, permission, policy and raw-query refusals still end the turn (issue 511).
- The log line for a refused assistant tool call names the tool, the reason and the argument names, never values (issue 511).
