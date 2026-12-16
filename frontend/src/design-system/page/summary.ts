/**
 * PRP-142 placeholder created by item 1 so the barrel never changes; item 2 owns this file and
 * wires the rule into `PageHeader`. Between the `h1` and the first content region a page has at
 * most one sentence of at most this many characters.
 */
export const PAGE_SUMMARY_MAX_CHARS = 160;

/** True when `text` fits the page-top rule (one sentence, at most 160 characters). */
export function isPageSummary(text: string): boolean {
  const trimmed = text.trim();
  if (trimmed === "" || trimmed.length > PAGE_SUMMARY_MAX_CHARS) return false;
  // A second sentence starts after ". ", "! " or "? ".
  return !/[.!?]\s+\S/.test(trimmed);
}
