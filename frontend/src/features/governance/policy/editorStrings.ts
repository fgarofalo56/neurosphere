/**
 * Strings of the policy draft editor (PRP-106 item 3). Shared governance-policy strings live in
 * `strings.ts`; nothing here is added to that module.
 */
export const EDITOR_STRINGS = {
  titleNew: "New policy",
  titleEdit: "Edit policy draft",
  description:
    "Policies are typed rules with bounded parameters; a saved draft changes nothing until it is published.",
  help: "There is no expression, query or code field. A saved draft changes nothing until it is published through an approved action.",
  backToList: "Back to the policies list",
  noDomainNext: "Choose a domain in the header, then this editor opens.",
  loading: "Loading the policy",
  noDomain: "Select a domain to edit a policy.",
  loadFailed: "Could not load this policy. Try again.",
  notFound: "This policy does not exist in this domain.",
  forbiddenTitle: "No access",
  forbiddenMessage:
    "The service declined the request. You need the govpolicy.write permission in this domain to edit policies.",
  unavailableTitle: "Policy editing is not enabled",
  unavailableMessage: "The governance policy service is not available in this deployment. Reason:",
  reference: "Reference",

  sectionPolicy: "Policy",
  sectionRules: "Rules",
  policyId: "Policy id",
  policyIdHint: "Lowercase letters, digits, dot, underscore or hyphen; 1 to 64 characters.",
  policyIdLocked: "The policy id cannot change once created.",
  displayName: "Name",
  displayNameHint: "1 to 128 characters. Not a person's name or email.",
  documentUrl: "Policy document link",
  documentUrlHint: "Optional. HTTPS only, no query string or fragment, up to 512 characters.",
  severity: "Severity",
  mode: "Enforcement mode",
  modeHint: "Audit records violations and never blocks. Off is not evaluated.",
  modeEnforceHint:
    "Enforce is set only by an approved action. Publishing a policy in enforce mode is refused (enforce_requires_mode_change); save it as audit and change the mode through the approved action.",

  ruleCount: (count: number, max: number): string => `${count} of ${max} rules`,
  ruleHeading: (index: number, ruleId: string, kind: string): string =>
    `Rule ${index}: ${ruleId === "" ? "(no id)" : ruleId} (${kind})`,
  ruleId: "Rule id",
  ruleIdHint: "Lowercase letters, digits, dot, underscore or hyphen; 1 to 64 characters.",
  ruleSeverity: "Severity override",
  ruleSeverityInherit: "Use the policy severity",
  addRuleKind: "Rule kind to add",
  addRule: "Add rule",
  addRuleAtMax: "A policy holds at most 32 rules.",
  moveUp: (index: number): string => `Move rule ${index} up`,
  moveDown: (index: number): string => `Move rule ${index} down`,
  removeRule: (index: number): string => `Remove rule ${index}`,
  noRules: "A policy needs at least one rule.",
  unknownKindTitle: (kind: string): string => `Unknown rule kind: ${kind}`,
  unknownKindBody:
    "This version of the console has no form for this kind. The rule is kept exactly as stored and is sent unchanged when you save.",
  unavailableKind:
    "This rule kind has no evaluator in this deployment yet, so the policy cannot be published while it holds this rule.",
  unavailableKindReason: (reason: string): string => ` Reason: ${reason}.`,

  appliesTo: "Applies to",
  appliesToHint: "Leave every list empty to cover every entity in the domain.",
  entityTypes: "Entity types",
  tags: "Tags",
  environments: "Environments",
  entityIds: "Entity ids",

  save: "Save draft",
  create: "Create policy",
  saving: "Saving",
  saved: "Draft saved. The server confirmed this version.",
  created: "Policy created as a draft.",
  fixErrors: "Fix the highlighted fields before saving.",
  notDraft:
    "This version is not an open draft, so it cannot be edited. Create a new draft to change it.",
  noOpenDraftPublished:
    "This policy was published after you opened it. There is no open draft to save into.",
  noOpenDraftRetired: "This policy was retired. There is no open draft to save into.",
  draftExists:
    "This policy already has an open draft. Open that draft instead of creating another.",
  policyExists: "A policy with this id already exists in this customer.",
  stale:
    "This draft was changed by someone else. Reload to see their version; your edits are not saved.",
  reload: "Reload",
  refusedTitle: "The server refused the draft",
  refusedReason: "Reason",
  refusedGeneric: "The draft could not be saved. Try again.",
  unavailableSave: "Saving is switched off in this deployment.",
  forbiddenSave: "You are not allowed to save policies in this domain.",
  publishRefusals: "Publish checks that would refuse this version",
  addItem: (what: string): string => `Add ${what}`,
  removeItem: (what: string, index: number): string => `Remove ${what} ${index}`,
  atMost: (max: number): string => `At most ${max}`,
  unknownValue: "unknown",
} as const;

/** Validation messages (field-level, client side; the server checks the same bounds). */
export const VALIDATION_STRINGS = {
  required: "Required.",
  slug: "Lowercase letters, digits, dot, underscore or hyphen; start with a letter or digit; up to 64 characters.",
  duplicateRuleId: "Rule ids must be unique within the policy.",
  nameLength: "1 to 128 characters.",
  httpsUrl: "An HTTPS link with no query string, fragment or credentials, up to 512 characters.",
  wholeNumber: "A whole number.",
  between: (min: number, max: number): string => `A whole number from ${min} to ${max}.`,
  atLeastItems: (min: number): string => `Add at least ${min}.`,
  atMostItems: (max: number): string => `At most ${max} entries.`,
  duplicate: "Duplicate entry.",
  pattern: "Not in the accepted format.",
  maxLength: (max: number): string => `At most ${max} characters.`,
  ruleCount: "A policy holds 1 to 32 rules.",
} as const;
