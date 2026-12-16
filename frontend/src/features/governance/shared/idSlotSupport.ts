/**
 * Test support for the PRP-142 names rule: no visible text outside an element marked
 * `data-slot="entity-id"` may look like a canonical id. Used by the page tests of the governance
 * family; it only reads the DOM it is given.
 */
const CANONICAL = /(?:commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+/i;

/** The text nodes under `root` that look like a canonical id and are not inside an id slot. */
export function canonicalIdsOutsideSlot(root: Element): string[] {
  const found: string[] = [];
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
    const text = node.textContent ?? "";
    if (!CANONICAL.test(text)) continue;
    const parent = node.parentElement;
    if (parent === null) continue;
    if (parent.closest('[data-slot="entity-id"]') !== null) continue;
    if (parent.closest("script, style") !== null) continue;
    found.push(text.trim());
  }
  return found;
}
