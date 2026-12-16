import "@testing-library/jest-dom/vitest";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { renderWithFakeApi } from "../map/__tests__/emptyNextSupport";
import { replayRoutes } from "./routes";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});
afterEach(cleanup);

describe("trace replay next steps", () => {
  it("names the next step when no domain is chosen", async () => {
    renderWithFakeApi(replayRoutes, "/replay/traces", () => ({}));
    const box = await screen.findByTestId("domain-required");
    expect(box.querySelector('[data-slot="empty-next-text"]')).not.toBeNull();
  });

  it("links an empty trace list to the live map", async () => {
    renderWithFakeApi(replayRoutes, "/replay/traces?domain_id=dom-1", (url) =>
      url.pathname.endsWith("/traces") ? { items: [], next_cursor: null } : {},
    );
    const box = await screen.findByTestId("empty-state");
    const link = await within(box).findByRole("link", { name: "Open the live map" });
    expect(link).toHaveAttribute("href", "/map");
  });

  it("keeps the read-only caveat in help, not under the title", async () => {
    renderWithFakeApi(replayRoutes, "/replay/traces?domain_id=dom-1", (url) =>
      url.pathname.endsWith("/traces") ? { items: [], next_cursor: null } : {},
    );
    await screen.findByTestId("empty-state");
    expect(document.querySelector('[data-slot="page-summary"]')?.textContent).toBe(
      "Step through the stored traces of one domain, span by span.",
    );
    expect(screen.queryByText(/Read-only view of stored/)).toBeNull();
    expect(screen.getByRole("button", { name: "About trace replay" })).toBeInTheDocument();
  });
});
