/**
 * Registration field rules (PRP-76 item 5). The patterns and bounds are copied from
 * packages/contracts/schemas/catalog/v1/common.schema.json ($defs tag, capability, environment,
 * semver) and match what the server enforces; the client check only saves a round trip.
 */
export const TAG_PATTERN = /^[a-z0-9][a-z0-9._-]{0,62}$/;
export const CAPABILITY_PATTERN = /^[a-z][a-z0-9_]{0,31}(\.[a-z][a-z0-9_]{0,31}){0,3}$/;
export const CAPABILITY_MAX_LENGTH = 128;
export const SEMVER_MAX_LENGTH = 128;
// Semantic Versioning 2.0.0 reference expression (the contract pattern).
export const SEMVER_PATTERN =
  /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$/;
export const MAX_TAGS = 32;
export const MAX_CAPABILITIES = 64;

export const ENVIRONMENTS = [
  "unknown",
  "production",
  "staging",
  "development",
  "test",
  "sandbox",
] as const;

export function isSemver(value: string): boolean {
  return value.length <= SEMVER_MAX_LENGTH && SEMVER_PATTERN.test(value);
}

/** Splits a comma or whitespace separated entry into unique, trimmed items (order kept). */
export function parseList(raw: string): readonly string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(/[\s,]+/)) {
    const item = part.trim();
    if (item !== "" && !seen.has(item)) {
      seen.add(item);
      out.push(item);
    }
  }
  return out;
}

export type ListKind = "tags" | "capabilities";

/** A problem key (see problemMessage in strings.ts) or undefined when the entry is valid. */
export function listProblem(kind: ListKind, raw: string): string | undefined {
  const items = parseList(raw);
  if (kind === "tags") {
    if (items.length > MAX_TAGS) return "too_many_tags";
    return items.every((t) => TAG_PATTERN.test(t)) ? undefined : "tag";
  }
  if (items.length > MAX_CAPABILITIES) return "too_many_capabilities";
  return items.every((c) => CAPABILITY_PATTERN.test(c) && c.length <= CAPABILITY_MAX_LENGTH)
    ? undefined
    : "capability";
}

/** Types the edge-assert allowlist accepts as `owned_by` sources (and that this form edits). */
const OWNER_TYPES: readonly string[] = ["agent", "tool", "model_deployment"];

export function supportsOwner(type: string): boolean {
  return OWNER_TYPES.includes(type);
}

/** Only an agent declares data scopes (`reads` / `writes` to grounding sources). */
export function supportsScopes(type: string): boolean {
  return type === "agent";
}

export type ScopeRelation = "reads" | "writes";

export interface ScopeDeclaration {
  readonly targetId: string;
  readonly relation: ScopeRelation;
  readonly label: string;
}

/** Edge declarations made beside the entity fields; written by the edge-assert route after save. */
export interface RegistrationExtras {
  readonly ownerId: string;
  readonly ownerLabel: string;
  readonly scopes: readonly ScopeDeclaration[];
}

export const NO_EXTRAS: RegistrationExtras = { ownerId: "", ownerLabel: "", scopes: [] };

export function hasEdgeDeclarations(extras: RegistrationExtras): boolean {
  return extras.ownerId !== "" || extras.scopes.length > 0;
}
