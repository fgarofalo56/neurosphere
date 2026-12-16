import "@testing-library/jest-dom/vitest";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { renderWithFakeApi } from "../map/__tests__/emptyNextSupport";
import { evaluationsRoutes } from "./routes";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

describe("evaluation results next steps", () => {
  it("names the next step when no domain is chosen", async () => {
    renderWithFakeApi(evaluationsRoutes, "/evaluations", () => ({}));
    await screen.findByTestId("evaluations-page");
    expect(document.querySelector('[data-slot="empty-next-text"]')).not.toBeNull();
  });

  it("links empty results to the quality dashboard", async () => {
    renderWithFakeApi(evaluationsRoutes, "/evaluations?domain_id=dom-1", (url) =>
      url.pathname.endsWith("/evaluations/results") || url.pathname.includes("evaluation")
        ? { items: [], next_cursor: null }
        : {},
    );
    const box = await screen.findByTestId("evaluations-empty");
    const link = await within(box).findByRole("link", { name: "Open the quality dashboard" });
    expect(link).toHaveAttribute("href", "/quality");
  });

  it("shows one summary sentence and keeps the rest in help", async () => {
    renderWithFakeApi(evaluationsRoutes, "/evaluations?domain_id=dom-1", () => ({
      items: [],
      next_cursor: null,
    }));
    await screen.findByTestId("evaluations-empty");
    expect(document.querySelector('[data-slot="page-summary"]')?.textContent).toBe(
      "Scores for the agents and models of this domain, by subject and dimension.",
    );
    expect(screen.getByRole("button", { name: "About evaluation results" })).toBeInTheDocument();
  });
});
