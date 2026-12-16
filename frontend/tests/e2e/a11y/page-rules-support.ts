import type { Page } from "@playwright/test";

// PRP-142 item 12: the page rules every route must meet in every layout, as plain DOM reads so they
// cannot drift from what a person sees. One place for the helpers; layout-rules.spec.ts runs them
// over every route sample times the three layouts (the five family specs it replaced each had a
// private copy).

/** A page top is one sentence of at most this many characters. */
export const SUMMARY_MAX_CHARS = 160;

/** `<cloud>:<customer>:<deployment>:...`; times such as 10:00:00 do not match (they start with a digit). */
export const CANONICAL_ID_SOURCE =
  "\\b[a-z][a-z0-9-]*:[a-z0-9][\\w.-]*:[a-z0-9][\\w.-]*:[\\w./:+-]+";

/** A machine reason code such as `source_unavailable`: snake_case, at least two parts. */
export const REASON_CODE = /^[a-z0-9]+(?:_[a-z0-9]+)+$/;

/** Routes whose job is to show capability availability: "unavailable" is data there. */
export const CAPABILITY_DATA_PATTERN = "/deploy/capabilities";

export interface PageFacts {
  readonly layout: string | null;
  readonly h1Count: number;
  readonly mainCount: number;
  /** Visible text nodes with a canonical id outside `data-slot="entity-id"`. */
  readonly canonicalLeaks: readonly string[];
  /** The text between the h1 and the first content region (empty when the page has no header). */
  readonly pageTopText: string;
  /** innerText of every KPI tile. */
  readonly kpiTexts: readonly string[];
  /** Visible tokens that contain "unavailable", with their snake_case-ness resolved by the caller. */
  readonly unavailableTokens: readonly string[];
  /** Empty states with neither a link nor a `data-slot="empty-next-text"`. */
  readonly emptyStatesWithoutNext: readonly string[];
}

/** Reads every fact under test in one round trip. */
export async function readPageFacts(page: Page): Promise<PageFacts> {
  return page.evaluate((canonicalSource) => {
    const canonical = new RegExp(canonicalSource, "i");
    const isVisible = (el: Element): boolean => {
      const html = el as HTMLElement;
      return typeof html.checkVisibility === "function" ? html.checkVisibility() : true;
    };
    const leaks: string[] = [];
    const unavailable: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (parent === null) continue;
      if (parent.closest("script, style, canvas, [aria-hidden='true']") !== null) continue;
      if (!isVisible(parent)) continue;
      const text = node.textContent ?? "";
      if (parent.closest('[data-slot="entity-id"]') === null && canonical.test(text)) {
        leaks.push(text.trim().slice(0, 120));
      }
      for (const token of text.split(/\s+/)) {
        if (/unavailable/i.test(token)) unavailable.push(token);
      }
    }
    // Between the h1 and the first content region: the text block of the page header, minus the
    // h1 itself. Page actions sit beside the block, not inside it.
    const header = document.querySelector('main [data-slot="page-header"]');
    const block = header?.firstElementChild ?? null;
    const h1 = block?.querySelector("h1") ?? null;
    const pageTop = Array.from(block?.childNodes ?? [])
      .filter((n) => n !== h1)
      .map((n) => n.textContent ?? "")
      .join(" ")
      .trim();
    const withoutNext = Array.from(document.querySelectorAll('[data-slot="empty-state"]'))
      .filter(
        (el) =>
          isVisible(el) && el.querySelector('a[href], [data-slot="empty-next-text"]') === null,
      )
      .map((el) => (el as HTMLElement).innerText.trim().slice(0, 120));
    return {
      layout: document.querySelector("[data-ui-layout]")?.getAttribute("data-ui-layout") ?? null,
      h1Count: document.querySelectorAll("h1").length,
      mainCount: document.querySelectorAll("main, [role='main']").length,
      canonicalLeaks: leaks,
      pageTopText: pageTop,
      kpiTexts: Array.from(document.querySelectorAll('[data-slot="kpi-card"]')).map(
        (el) => (el as HTMLElement).innerText,
      ),
      unavailableTokens: unavailable,
      emptyStatesWithoutNext: withoutNext,
    };
  }, CANONICAL_ID_SOURCE);
}

/** More than one sentence: a sentence end followed by the start of another one. */
export function sentenceCount(text: string): number {
  const trimmed = text.trim();
  if (trimmed === "") return 0;
  return (trimmed.match(/[.!?](?=\s+[A-Z0-9"'(])/g) ?? []).length + 1;
}

/** "unavailable" tokens that are not machine reason codes (snake_case) and not capability data. */
export function proseUnavailable(facts: PageFacts, pattern: string): string[] {
  if (pattern === CAPABILITY_DATA_PATTERN) return [];
  return facts.unavailableTokens.filter((token) => !REASON_CODE.test(token.replace(/[^\w]/g, "")));
}
