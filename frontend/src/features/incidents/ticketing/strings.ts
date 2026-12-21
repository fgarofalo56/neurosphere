/** Strings for the incident ticket panel (PRP-133 item 6). Plain sentences, no markup. */
export const TICKET_STRINGS = {
  title: "Create a ticket",
  intro:
    "Hand this incident to the team's ticket system. The ticket holds ids and links only, and someone other than you must approve it.",
  open: "Create ticket",
  loading: "Loading the ticket.",
  loadFailed: "The ticket could not be prepared.",
  systemsLabel: "Ticket systems",
  available: "available",
  notBuilt: "not built",
  unavailable: "not available",
  previewTitle: "This exact ticket would be created",
  repository: "Repository",
  ticketTitle: "Title",
  body: "Body",
  undo: "Undo",
  hidden: (n: number): string =>
    `${String(n)} affected entities are outside your scope and are not listed in the ticket.`,
  noPreview: "No ticket can be prepared here.",
  allowAdditional: "This incident already has a ticket or a ticket request; request another one",
  request: "Request ticket",
  requesting: "Requesting",
  requested:
    "Requested. The ticket waits for approval by someone else, then the action executor creates it.",
  openAction: "Open the action",
  intentsTitle: "Ticket requests",
  record: "Record on incident",
  recorded: "recorded on the incident",
  linksTitle: "Tickets",
  close: "Close",
} as const;

/** Reason codes the API returns, in words. Unknown codes are shown as they are. */
export const TICKET_REASONS: Readonly<Record<string, string>> = {
  tickets_github_disabled: "GitHub Issues is switched off in this deployment",
  ticket_host_outside_cloud: "GitHub is outside this deployment's cloud",
  ticket_host_invalid: "the configured GitHub host is not allowed",
  tickets_github_repository_unconfigured: "no ticket repository is configured",
  tickets_github_credential_unconfigured: "no ticket credential reference is configured",
  tickets_github_settings_invalid: "the ticket settings are invalid",
  tickets_github_unavailable: "GitHub Issues is not available",
};

export function reasonText(reason: string | null): string {
  if (reason === null) return "";
  return TICKET_REASONS[reason] ?? reason;
}
