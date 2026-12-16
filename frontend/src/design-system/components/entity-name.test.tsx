import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppThemeProvider } from "../AppThemeProvider";
import { EntityName } from "./EntityName";
import { humanizeId } from "./humanizeId";
import { TEST_LAYOUTS, TEST_MODES, renderInLayout, resetLayoutStore } from "./layoutTestSupport";

afterEach(() => {
  cleanup();
  resetLayoutStore();
  vi.restoreAllMocks();
});

// Built at runtime so no scanner mistakes a fixture for a real identifier.
const ID = ["commercial", "acme", "prod", "agent", "billing-assistant"].join(":");

describe("EntityName", () => {
  it("shows the name first and the id second, in monospace, inside data-slot=entity-id", () => {
    const { container } = render(
      <AppThemeProvider>
        <EntityName name="Billing assistant" id={ID} kind="agent" />
      </AppThemeProvider>,
    );
    const root = container.querySelector("[data-entity-kind]");
    expect(root?.firstElementChild?.textContent).toBe("Billing assistant");
    const idEl = container.querySelector('[data-slot="entity-id"]');
    expect(idEl?.textContent).toBe(ID);
    expect(container.querySelectorAll('[data-slot="entity-id"]')).toHaveLength(1);
  });

  it("no visible text outside the entity-id slot is a canonical id", () => {
    const { container } = render(
      <AppThemeProvider>
        <EntityName id={ID} />
      </AppThemeProvider>,
    );
    const clone = container.cloneNode(true) as HTMLElement;
    clone.querySelectorAll('[data-slot="entity-id"]').forEach((el) => {
      el.remove();
    });
    expect(clone.textContent).not.toContain(":");
    expect(clone.textContent).toContain("Billing assistant");
  });

  it("derives a readable name when the name is missing, blank, or equal to the id", () => {
    for (const name of [undefined, null, "  ", ID]) {
      const { container, unmount } = render(
        <AppThemeProvider>
          <EntityName name={name} id={ID} />
        </AppThemeProvider>,
      );
      expect(container.querySelector('[data-slot="entity-name"]')?.textContent).toBe(
        humanizeId(ID),
      );
      unmount();
    }
  });

  it("the copy control has an accessible name and copies the id", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...window.navigator, clipboard: { writeText } });
    render(
      <AppThemeProvider>
        <EntityName name="Billing assistant" id={ID} kind="agent" />
      </AppThemeProvider>,
    );
    const button = screen.getByRole("button", { name: "Copy agent id of Billing assistant" });
    fireEvent.click(button);
    expect(writeText).toHaveBeenCalledWith(ID);
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toBe("Copied");
    });
    vi.unstubAllGlobals();
  });

  it("does not throw when the clipboard is unavailable", () => {
    vi.stubGlobal("navigator", { ...window.navigator, clipboard: undefined });
    render(
      <AppThemeProvider>
        <EntityName id={ID} />
      </AppThemeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Copy id of/ }));
    expect(screen.getByRole("status").textContent).toBe("");
    vi.unstubAllGlobals();
  });

  it("does not throw when writeText throws synchronously or is not a function", () => {
    for (const clipboard of [
      {
        writeText: () => {
          throw new Error("blocked by permissions policy");
        },
      },
      {},
    ]) {
      vi.stubGlobal("navigator", { ...window.navigator, clipboard });
      const { unmount } = render(
        <AppThemeProvider>
          <EntityName id={ID} />
        </AppThemeProvider>,
      );
      fireEvent.click(screen.getByRole("button", { name: /Copy id of/ }));
      expect(screen.getByRole("status").textContent).toBe("");
      unmount();
    }
    vi.unstubAllGlobals();
  });

  for (const layoutId of TEST_LAYOUTS) {
    for (const mode of TEST_MODES) {
      it(`${layoutId} / ${mode}: renders name, id and copy control`, () => {
        const { container } = renderInLayout(layoutId, mode, <EntityName name="Billing" id={ID} />);
        expect(container.querySelector('[data-slot="entity-id"]')?.textContent).toBe(ID);
        expect(screen.getByRole("button", { name: "Copy id of Billing" })).toBeTruthy();
      });
    }
  }
});

describe("humanizeId", () => {
  it("keeps its existing behaviour", () => {
    expect(humanizeId("commercial:acme:prod:domain:viewer-only")).toBe("Viewer only");
    expect(humanizeId("a/b/some_thing")).toBe("Some thing");
    expect(humanizeId("fooBar")).toBe("Foo bar");
  });

  it("returns a sensible non-empty string for degenerate ids", () => {
    for (const id of [":", "::", "//", "-", "   ", ""]) {
      expect(humanizeId(id), JSON.stringify(id)).toBe("Unnamed");
    }
    expect(humanizeId("a:b:")).toBe("B");
    expect(humanizeId("???")).toBe("Unnamed");
  });
});
