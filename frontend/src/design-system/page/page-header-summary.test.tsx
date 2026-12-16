import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderInLayout, resetLayoutStore, TEST_LAYOUTS } from "../components/layoutTestSupport";
import { PAGE_SUMMARY_MAX_CHARS, isPageSummary, resetPageSummaryWarnings } from "./summary";
import { PageHeader, PageTemplate } from "./index";

let warn: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  resetPageSummaryWarnings();
  warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  resetLayoutStore();
  vi.restoreAllMocks();
});

describe("the 160-character rule", () => {
  it("accepts one sentence up to the limit and rejects the rest", () => {
    expect(PAGE_SUMMARY_MAX_CHARS).toBe(160);
    expect(isPageSummary("x".repeat(160))).toBe(true);
    expect(isPageSummary("x".repeat(161))).toBe(false);
    expect(isPageSummary("One sentence.")).toBe(true);
    expect(isPageSummary("First sentence. Second sentence.")).toBe(false);
    expect(isPageSummary("   ")).toBe(false);
  });

  it("warns in development for a long summary and still renders it", () => {
    const long = "x".repeat(161);
    renderInLayout("briefing", "light", <PageHeader title="T" summary={long} />);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(String(warn.mock.calls[0]?.[0])).toContain("160");
    expect(screen.getByText(long)).toBeTruthy();
  });

  it("warns for a long description (the older prop) too", () => {
    renderInLayout("briefing", "light", <PageHeader title="T" description={"y".repeat(200)} />);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(String(warn.mock.calls[0]?.[0])).toContain("description");
  });

  it("warns for a second sentence", () => {
    renderInLayout("briefing", "light", <PageHeader title="T" summary="One. Two." />);
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("is silent for a compliant summary, for 160 characters exactly, and for an element", () => {
    renderInLayout(
      "briefing",
      "light",
      <>
        <PageHeader title="A" summary="Every agent in this domain." />
        <PageHeader title="B" description={"z".repeat(160)} />
        <PageHeader title="C" description={<a href="/x">Back</a>} />
      </>,
    );
    expect(warn).not.toHaveBeenCalled();
  });

  it("warns once per distinct text, not on every render", () => {
    const long = "w".repeat(170);
    const { rerender } = renderInLayout(
      "briefing",
      "light",
      <PageHeader title="T" summary={long} />,
    );
    rerender(<PageHeader title="T" summary={long} />);
    expect(warn).toHaveBeenCalledTimes(1);
  });
});

describe("PageHeader summary and help", () => {
  it("summary wins over description", () => {
    renderInLayout("briefing", "light", <PageHeader title="T" summary="New" description="Old" />);
    expect(screen.getByText("New")).toBeTruthy();
    expect(screen.queryByText("Old")).toBeNull();
  });

  it("description alone still renders, as before", () => {
    renderInLayout("briefing", "light", <PageHeader title="T" description="Pending items" />);
    expect(screen.getByText("Pending items")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("help opens in a popover from a labelled button; its text is not in the page top", () => {
    const { container } = renderInLayout(
      "briefing",
      "light",
      <PageHeader title="T" summary="One sentence." help={<span>Longer caveat text.</span>} />,
    );
    expect(screen.queryByText("Longer caveat text.")).toBeNull();
    const button = screen.getByRole("button", { name: "About this page" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(button);
    expect(screen.getByText("Longer caveat text.", { exact: false })).toBeTruthy();
    expect(container.querySelector('[data-slot="page-summary"]')?.textContent).toBe(
      "One sentence.",
    );
  });

  it("a custom help label is the button's accessible name", () => {
    renderInLayout(
      "briefing",
      "light",
      <PageHeader title="T" summary="S." help="Caveat" helpLabel="About cost figures" />,
    );
    expect(screen.getByRole("button", { name: "About cost figures" })).toBeTruthy();
  });

  it("PageTemplate passes summary, help and helpLabel through and keeps one h1", () => {
    renderInLayout(
      "briefing",
      "light",
      <PageTemplate title="Cost" summary="Spend this month." help="Caveat" helpLabel="About spend">
        <p>body</p>
      </PageTemplate>,
    );
    expect(screen.getAllByRole("heading")).toHaveLength(1);
    expect(screen.getByText("Spend this month.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "About spend" })).toBeTruthy();
  });

  for (const layoutId of TEST_LAYOUTS) {
    it(`${layoutId}: renders title, summary and help button`, () => {
      renderInLayout(layoutId, "light", <PageHeader title="T" summary="S." help="Caveat" />);
      expect(screen.getByRole("heading", { level: 1, name: "T" })).toBeTruthy();
      expect(screen.getByRole("button", { name: "About this page" })).toBeTruthy();
    });
  }
});
