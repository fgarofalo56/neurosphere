import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { axe } from "vitest-axe";

/** WCAG 2.x A/AA rule tags (NS-10 targets WCAG 2.2 AA plus Section 508). */
export const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] as const;

export interface AxeViolationSummary {
  readonly id: string;
  readonly impact: string | null | undefined;
  readonly nodes: number;
}

/**
 * Waits for running fades and transitions to end, so colour contrast is measured on the final
 * colours and not mid fade-in (#637). Endless animations (spinners) are not waited for.
 */
export async function animationsFinished(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const ending = () =>
      document
        .getAnimations()
        .filter(
          (a) =>
            a.playState === "running" &&
            a.effect?.getComputedTiming().iterations !== Number.POSITIVE_INFINITY,
        );
    // One animation's end can start the next, so ask again until none is left.
    for (let pass = 0; pass < 5 && ending().length > 0; pass += 1) {
      await Promise.all(ending().map((a) => a.finished.catch(() => undefined)));
    }
  });
}

/** Playwright: run axe against the current page and return a compact violation list. */
export async function axeViolations(page: Page): Promise<AxeViolationSummary[]> {
  await animationsFinished(page);
  // Fluent's Tabster root sentinels are 1px aria-hidden focus stops (aria-hidden-focus); every
  // other axe spec already excludes them, see a11y/axe-support.ts TABSTER_SENTINEL.
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  return results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
}

/**
 * Vitest (jsdom): run axe on a rendered container; use with
 * `expect(await axeViolationsFor(container)).toHaveNoViolations()`.
 * jsdom has no layout, so colour-contrast is disabled here and covered by Playwright.
 */
export function axeViolationsFor(container: Element) {
  return axe(container, { rules: { "color-contrast": { enabled: false } } });
}
