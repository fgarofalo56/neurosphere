/**
 * PRP-142 placeholder created by item 1 so the barrel never changes; item 2 owns this file and
 * wires the rule into `PageHeader`. Between the `h1` and the first content region a page has at
 * most one sentence of at most this many characters.
 */
export const PAGE_SUMMARY_MAX_CHARS = 160;

const warned = new Set<string>();

/**
 * Development-only check of the page-top rule. Warns once per distinct text through
 * `console.warn` when `text` is not a one-sentence summary of at most 160 characters; never
 * changes what is rendered and is silent in production builds. Returns whether the text fits.
 */
export function checkPageSummary(text: string, source: string): boolean {
  const fits = text.trim() === "" || isPageSummary(text);
  if (!fits && import.meta.env.DEV && !warned.has(text)) {
    warned.add(text);
    console.warn(
      `[PageHeader] ${source} should be one sentence of at most ${PAGE_SUMMARY_MAX_CHARS} characters ` +
        `(${text.trim().length} given). Move caveats into the help popover: "${text.slice(0, 60)}"`,
    );
  }
  return fits;
}

/** Clears the once-per-text memory; for tests. */
export function resetPageSummaryWarnings(): void {
  warned.clear();
}

/** True when `text` fits the page-top rule (one sentence, at most 160 characters). */
export function isPageSummary(text: string): boolean {
  const trimmed = text.trim();
  if (trimmed === "" || trimmed.length > PAGE_SUMMARY_MAX_CHARS) return false;
  // A second sentence starts after ". ", "! " or "? ".
  return !/[.!?]\s+\S/.test(trimmed);
}
