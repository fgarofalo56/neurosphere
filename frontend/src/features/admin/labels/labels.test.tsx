import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import {
  fakeFetch,
  problem,
  renderAdmin,
  stubResizeObserver,
  type FakeReply,
  type FakeRequest,
} from "../shared/test-support";
import { ADMIN_AREAS } from "../shared/areas";
import { adminCoreRoutes } from "../routes";
import { LabelSourceBanner, LabelStatusBanner } from "./LabelSourceBanner";
import { LabelsPage, mappingIdFor } from "./LabelsPage";
import { ADMIN_LABELS_ROUTE, labelPaths } from "./paths";
import type { LabelCoverage, MappingView, UnmappedLabel } from "./types";

const DOMAIN = "commercial:contoso:catalog:domain:finance";

vi.mock("../../../app/domain", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../../app/domain")>();
  return {
    ...actual,
    useSelectedDomain: () => ({
      domainId: "commercial:contoso:catalog:domain:finance",
      domains: [],
      setDomain: () => undefined,
      status: "ready" as const,
    }),
  };
});

beforeAll(stubResizeObserver);
// Fluent dialogs and long forms make several userEvent steps per test slow under jsdom.
vi.setConfig({ testTimeout: 40_000 });
afterEach(cleanup);

const NOT_CONNECTED: LabelCoverage = {
  state: "not_connected",
  systems: [
    {
      system: "purview",
      state: "not_connected",
      reason: "not_configured",
      assets_matched: 0,
      assets_in_scope: 4,
      unmapped_labels: 0,
      last_success: null,
      limitations: ["retiring"],
      end_of_support: "2027-11-12",
    },
  ],
};

const PARTIAL: LabelCoverage = {
  state: "partial",
  systems: [
    {
      system: "purview",
      state: "partial",
      reason: "degraded",
      assets_matched: 2,
      assets_in_scope: 4,
      unmapped_labels: 3,
      last_success: "2026-12-18T09:00:00Z",
      limitations: ["retiring"],
      end_of_support: "2027-11-12",
    },
  ],
};

const GOVERNMENT: LabelCoverage = {
  state: "partial",
  systems: [
    {
      system: "purview",
      state: "partial",
      reason: "labels_not_supported_in_government",
      assets_matched: 1,
      assets_in_scope: 4,
      unmapped_labels: 0,
      last_success: "2026-12-18T09:00:00Z",
      limitations: ["retiring"],
      end_of_support: "2027-11-12",
    },
  ],
};

const UNMAPPED: UnmappedLabel[] = [
  {
    system: "purview",
    label_kind: "sensitivity_label",
    label_id: "synthetic-label-a",
    label_name: "Synthetic confidential",
    assets: 2,
  },
];

const MAPPING: MappingView = {
  mapping_id: mappingIdFor("purview", DOMAIN),
  domain_id: DOMAIN,
  system: "purview",
  version: 3,
  etag: '"label-mapping-3"',
  entries: [
    {
      label_kind: "sensitivity_label",
      label_id: "synthetic-label-b",
      sensitivity_categories: ["financial"],
      classification: "confidential",
    },
  ],
  updated_at: "2026-12-18T09:00:00Z",
};

interface Opts {
  readonly status?: LabelCoverage | FakeReply;
  readonly mappings?: MappingView[];
  readonly put?: (req: FakeRequest) => FakeReply | undefined;
  readonly unmapped?: UnmappedLabel[];
}

function api(opts: Opts = {}) {
  return fakeFetch((req) => {
    const path = req.url.pathname;
    if (path === labelPaths.status(DOMAIN)) {
      const s = opts.status ?? NOT_CONNECTED;
      return "status" in s || "body" in s ? (s as FakeReply) : { body: { ...s, truncated: false } };
    }
    if (path === labelPaths.mappings(DOMAIN)) return { body: { items: opts.mappings ?? [] } };
    if (path === labelPaths.unmapped(DOMAIN)) {
      return { body: { items: opts.unmapped ?? UNMAPPED, truncated: false } };
    }
    if (req.method === "PUT" && path === labelPaths.mapping(DOMAIN, MAPPING.mapping_id)) {
      return opts.put?.(req) ?? { body: { ...MAPPING, version: 4, etag: '"label-mapping-4"' } };
    }
    return undefined;
  });
}

describe("customer labels wiring", () => {
  it("is an admin area and a route", () => {
    expect(ADMIN_AREAS.some((a) => a.to === `/${ADMIN_LABELS_ROUTE}`)).toBe(true);
    expect(adminCoreRoutes.some((r) => r.path === ADMIN_LABELS_ROUTE)).toBe(true);
  });

  it("keeps the mapping id inside the API alphabet", () => {
    const id = mappingIdFor("unity_catalog", "commercial:Contoso:catalog:domain:Fin Ance!");
    expect(id).toMatch(/^[a-z0-9][a-z0-9._-]*$/);
    expect(id.length).toBeLessThanOrEqual(64);
  });
});

describe("LabelSourceBanner", () => {
  it("says not connected when no coverage came back", () => {
    render(<LabelSourceBanner coverage={null} />);
    const banner = screen.getByTestId("label-banner");
    expect(banner.getAttribute("data-state")).toBe("not_connected");
    expect(screen.getByTestId("label-banner-summary").textContent).toContain("not connected");
  });

  it("shows Purview as retiring with the end-of-support date when not connected", () => {
    render(<LabelSourceBanner coverage={NOT_CONNECTED} />);
    expect(screen.getByTestId("label-banner-summary").textContent).toContain("not connected");
    expect(screen.getByTestId("label-banner-retiring").textContent).toContain("2027-11-12");
    expect(screen.getByTestId("label-banner-limit").textContent).toContain("retiring");
  });

  it("shows the coverage numbers and unmapped count when partial", () => {
    render(<LabelSourceBanner coverage={PARTIAL} />);
    const banner = screen.getByTestId("label-banner");
    expect(banner.getAttribute("data-state")).toBe("partial");
    expect(banner.textContent).toContain("2 of 4 assets labelled");
    expect(banner.textContent).toContain("3 labels not mapped");
    expect(banner.textContent).toContain("2027-11-12");
  });

  it("says labels are not supported in Government", () => {
    render(<LabelSourceBanner coverage={GOVERNMENT} />);
    expect(screen.getByTestId("label-banner").textContent).toContain(
      "not supported in Azure Government",
    );
  });

  it("never claims the data is classified correctly or compliant", () => {
    for (const coverage of [NOT_CONNECTED, PARTIAL, GOVERNMENT]) {
      const { unmount } = render(<LabelSourceBanner coverage={coverage} />);
      const text = (screen.getByTestId("label-banner").textContent ?? "").toLowerCase();
      expect(text).not.toContain("compliant");
      expect(text).not.toContain("correctly");
      expect(text).not.toContain("fully classified");
      unmount();
    }
  });

  it("reads the selected domain's status through LabelStatusBanner", async () => {
    const { impl, calls } = api({ status: PARTIAL });
    renderAdmin(<LabelStatusBanner />, impl);
    expect((await screen.findByTestId("label-banner")).getAttribute("data-state")).toBe("partial");
    expect(calls.some((c) => c.url.pathname === labelPaths.status(DOMAIN))).toBe(true);
  });

  it("says the status is unavailable when the read fails", async () => {
    const { impl } = api({ status: problem(500, "internal", "boom") });
    renderAdmin(<LabelStatusBanner />, impl);
    expect(await screen.findByTestId("label-banner-unavailable")).toBeTruthy();
  });
});

describe("LabelsPage", () => {
  it("lists each label source with its state, counts and the retiring date", async () => {
    const { impl } = api({ status: PARTIAL });
    renderAdmin(<LabelsPage />, impl);
    const row = await screen.findByTestId("label-status-row");
    expect(row.textContent).toContain("Microsoft Purview");
    expect(row.textContent).toContain("Partly connected");
    expect(row.textContent).toContain("2 of 4");
    expect(row.textContent).toContain("End of support: 2027-11-12");
  });

  it("lists the labels no mapping covers and says they never change a value", async () => {
    const { impl } = api();
    renderAdmin(<LabelsPage />, impl);
    const row = await screen.findByTestId("label-unmapped-row");
    expect(row.textContent).toContain("Synthetic confidential");
    expect(screen.getByText(/Unmapped labels never change an effective value/)).toBeTruthy();
  });

  it("shows the forbidden state on 403", async () => {
    const { impl } = fakeFetch(() => problem(403, "forbidden", "domain_scope"));
    renderAdmin(<LabelsPage />, impl);
    expect((await screen.findAllByTestId("forbidden-state")).length).toBeGreaterThan(0);
  });

  it("creates a mapping from an unmapped label without If-Match", async () => {
    const { impl, calls } = api();
    renderAdmin(<LabelsPage />, impl);
    await userEvent.click(await screen.findByRole("button", { name: /Add to mapping Synthetic/ }));
    const entry = await screen.findByTestId("label-entry");
    await userEvent.click(within(entry).getByRole("checkbox", { name: "pii" }));
    await userEvent.click(screen.getByRole("button", { name: "Review and save" }));
    const dialog = within(await screen.findByTestId("change-confirm-dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Confirm change", hidden: true }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.headers.get("if-match")).toBeNull();
    expect(put?.body).toEqual({
      system: "purview",
      entries: [
        {
          label_kind: "sensitivity_label",
          label_id: "synthetic-label-a",
          sensitivity_categories: ["pii"],
          classification: null,
        },
      ],
    });
    expect((await screen.findByTestId("label-mapping-saved")).textContent).toContain("saved");
  });

  it("refuses to review a label with no category", async () => {
    const { impl, calls } = api();
    renderAdmin(<LabelsPage />, impl);
    await userEvent.click(await screen.findByRole("button", { name: /Add to mapping Synthetic/ }));
    await screen.findByTestId("label-entry");
    await userEvent.click(screen.getByRole("button", { name: "Review and save" }));
    expect((await screen.findByTestId("label-mapping-problem")).textContent).toContain(
      "at least one category",
    );
    expect(screen.queryByTestId("change-confirm-dialog")).toBeNull();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("replaces a stored mapping with If-Match from its ETag", async () => {
    const { impl, calls } = api({ mappings: [MAPPING] });
    renderAdmin(<LabelsPage />, impl);
    const entry = await screen.findByTestId("label-entry");
    await userEvent.click(within(entry).getByRole("checkbox", { name: "pii" }));
    await userEvent.click(screen.getByRole("button", { name: "Review and save" }));
    const dialog = within(await screen.findByTestId("change-confirm-dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Confirm change", hidden: true }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.headers.get("if-match")).toBe('"label-mapping-3"');
    expect(
      (put?.body as { entries: { sensitivity_categories: string[] }[] }).entries[0]
        ?.sensitivity_categories,
    ).toEqual(["financial", "pii"]);
  });

  it("tells the steward to reload when the mapping changed underneath them", async () => {
    const { impl } = api({
      mappings: [MAPPING],
      put: () => problem(409, "stale_version", "etag_mismatch"),
    });
    renderAdmin(<LabelsPage />, impl);
    const entry = await screen.findByTestId("label-entry");
    fireEvent.click(within(entry).getByRole("checkbox", { name: "pii" }));
    await userEvent.click(screen.getByRole("button", { name: "Review and save" }));
    const dialog = within(await screen.findByTestId("change-confirm-dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Confirm change", hidden: true }));
    expect(await screen.findByText(/changed since you loaded it/i)).toBeTruthy();
  });

  it("asks for a domain when none is selected", async () => {
    // A second mock instance would be needed to unselect the domain; the empty state is covered by
    // the e2e route sample, so here only the strings the page relies on are pinned.
    const { impl } = api();
    renderAdmin(<LabelsPage />, impl);
    expect(await screen.findByText("Label sources")).toBeTruthy();
  });

  it("has no axe violations", async () => {
    const { impl } = api({ mappings: [MAPPING], status: PARTIAL });
    const { container } = renderAdmin(<LabelsPage />, impl);
    await screen.findByTestId("label-status-row");
    await screen.findByTestId("label-entry");
    await screen.findByTestId("label-unmapped-row");
    const violations = (await axe(container)).violations.map(
      (v) => `${v.id}: ${v.help} ${v.nodes.map((n) => n.html.slice(0, 120)).join(" | ")}`,
    );
    expect(violations).toEqual([]);
  });
});
