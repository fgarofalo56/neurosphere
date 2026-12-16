import type { ReactElement } from "react";

/** A canonical id: `<cloud>:<customer>:<source>:...` (commercial or government cloud first). */
const CANONICAL_PREFIX = /^(commercial|government):/;

/** True when the text starts like a canonical id and so must stay inside the id slot. */
export function looksLikeCanonicalId(value: string): boolean {
  return CANONICAL_PREFIX.test(value.trim());
}

/**
 * PRP-142: a raw parameter value that may be a canonical id (an allow-list entry, an applies-to
 * id). An id goes inside `data-slot="entity-id"`; any other value is plain text. The id itself is
 * never changed or shortened.
 */
export function IdOrText({ value }: { readonly value: string }): ReactElement {
  return looksLikeCanonicalId(value) ? <span data-slot="entity-id">{value}</span> : <>{value}</>;
}
