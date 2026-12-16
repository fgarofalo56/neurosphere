/**
 * Registration wording. Nothing here says an entity or an estate is complete or compliant: it
 * reports what was saved and what each relationship request returned.
 */
export const REGISTRATION_STRINGS = {
  fieldLabels: {
    tags: "Tags",
    capabilities: "Capabilities",
    environment: "Environment",
    semver: "Semantic version",
    agent_id: "Agent id",
    version_label: "Version label",
  } as Readonly<Record<string, string>>,
  hints: {
    tags: "Comma or space separated. Lowercase letters, digits, dot, underscore or hyphen; up to 32.",
    capabilities: "Comma or space separated, dot-namespaced such as document.summarize; up to 64.",
    semver: "Optional. Semantic Versioning, for example 1.4.0 or 2.0.0-rc.1.",
  } as Readonly<Record<string, string>>,
  problems: {
    required: "This field is required.",
    token:
      "Use lowercase letters, digits, dot, underscore or hyphen; start with a letter or digit.",
    url: "Use an https URL with a lowercase host and a path ending in /mcp.",
    tag: "Each tag must be lowercase letters, digits, dot, underscore or hyphen, up to 63 characters, starting with a letter or digit.",
    capability:
      "Each capability must be one to four dot-separated lowercase segments, for example document.summarize.",
    too_many_tags: "At most 32 tags.",
    too_many_capabilities: "At most 64 capabilities.",
    semver: "Not a valid semantic version. Use MAJOR.MINOR.PATCH, for example 1.4.0.",
  } as Readonly<Record<string, string>>,
  owner: {
    label: "Owner",
    none: "No owner declared",
    hint: "Active owners in this domain. Saved as an owned_by relationship after the entity is saved.",
    empty: "No active owners were found in this domain.",
    emptyNext: "Open the catalog to add an owner",
    failed: "The owner list could not be loaded.",
  },
  scopes: {
    title: "Declared data scopes",
    sourceLabel: "Grounding source",
    accessLabel: "Access",
    choose: "Choose a grounding source",
    reads: "Reads",
    writes: "Writes",
    add: "Add data scope",
    remove: "Remove",
    hint: "Saved as reads or writes relationships after the entity is saved. They are relationships, not entity fields.",
    empty: "No active grounding sources were found in this domain.",
    emptyNext: "Open the catalog to add a grounding source",
    failed: "The grounding source list could not be loaded.",
    none: "No data scopes declared.",
    loadMore: "Load more",
  },
  diff: {
    owner: "owner (owned_by)",
    scope: (relation: string, id: string): string => `data scope (${relation}) ${id}`,
    none: "(none)",
  },
  result: {
    title: "Save result",
    entitySaved: (id: string): string => `Entity saved: ${id}.`,
    edgesTitle: "Relationship requests",
    summary: (created: number, existed: number, failed: number): string =>
      `${String(created)} created, ${String(existed)} already existed, ${String(failed)} failed.`,
    created: "Created",
    existed: "Already existed",
    failed: "Failed",
    ownedBy: "owned_by",
    done: "Done",
    noEdges: "No relationships were requested.",
    pending: "Requesting relationships...",
    warningTitle: "Saved with a warning",
    warnings: {
      revision_write_failed:
        "The entity was saved, but its revision could not be written. History will show a gap for this version.",
    } as Readonly<Record<string, string>>,
    unknownWarning: (code: string): string => `The service reported a warning: ${code}.`,
    reasons: {
      invalid_entity_id: "An id was not a valid entity id.",
      relation_not_allowed: "This relationship is not allowed.",
      source_type_not_allowed: "This entity type cannot be the source of that relationship.",
      target_type_not_allowed: "The chosen target is the wrong type for that relationship.",
      scope_mismatch: "The id belongs to another customer or cloud.",
      domain_not_curatable: "You cannot curate the domain of this entity.",
      source_not_found: "The saved entity was not found.",
      target_not_found: "The chosen target was not found in your scope.",
    } as Readonly<Record<string, string>>,
    unknownReason: (code: string): string => `The service refused the request (${code}).`,
  },
  errors: {
    invalid_version_label: "The semantic version is not valid. Use MAJOR.MINOR.PATCH.",
    registration_blocked:
      "A registration policy in enforce mode blocks making this version active until it is approved.",
  } as Readonly<Record<string, string>>,
  runAs: "Run-as identity (not available yet)",
} as const;

export function problemMessage(problem: string): string {
  return REGISTRATION_STRINGS.problems[problem] ?? REGISTRATION_STRINGS.problems["required"] ?? "";
}
