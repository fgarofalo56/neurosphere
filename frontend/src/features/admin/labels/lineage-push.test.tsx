import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { fakeFetch, renderAdmin, stubResizeObserver, type FakeReply } from "../shared/test-support";
import {
  LineagePushPanel,
  lineagePaths,
  unavailableText,
  type LineagePreview,
} from "./LineagePushPanel";

const DOMAIN = "commercial:contoso:catalog:domain:finance";

beforeAll(stubResizeObserver);
vi.setConfig({ testTimeout: 40_000 });
afterEach(cleanup);

const PREVIEW: LineagePreview = {
  domain_id: DOMAIN,
  target_system: "unity_catalog",
  include_inferred: false,
  export_id: "lx-0123456789abcdef0123456789abcdef",
  digest: "a".repeat(64),
  edges: [
    {
      source_id: "commercial:contoso:foundry:agent:fin-bot",
      target_id: "commercial:contoso:foundry:grounding_source:orders",
      relation_type: "reads",
      external_target_ref: "main.sales.orders",
      status: "asserted",
      evidence_count: 1,
    },
  ],
  planned: [
    { kind: "external_metadata", name: "ns_aaaaaaaaaaaa_bbbbbbbbbbbb" },
    { kind: "relationship", name: "main.sales.orders -> ns_aaaaaaaaaaaa_bbbbbbbbbbbb" },
  ],
  skipped: { inferred_excluded: 1 },
  truncated: false,
  availability: { system: "unity_catalog", available: true, reason: null },
};

function api(preview: LineagePreview | FakeReply = PREVIEW) {
  return fakeFetch((req) => {
    const path = req.url.pathname;
    if (req.method === "GET" && path === lineagePaths.preview(DOMAIN)) {
      return "status" in preview || "body" in preview ? (preview as FakeReply) : { body: preview };
    }
    if (req.method === "POST" && path === lineagePaths.drafts(DOMAIN)) {
      return { status: 201, body: { intent: { intent_id: "i-1" }, advisory: false } };
    }
    return undefined;
  });
}

describe("LineagePushPanel", () => {
  it("loads nothing until asked", () => {
    const { impl, calls } = api();
    renderAdmin(<LineagePushPanel domain={DOMAIN} />, impl);
    expect(calls.filter((c) => c.url.pathname.startsWith("/api/v1/catalog/lineage"))).toEqual([]);
  });

  it("previews the edges and every object the push creates, by name", async () => {
    const { impl, calls } = api();
    renderAdmin(<LineagePushPanel domain={DOMAIN} />, impl);
    await userEvent.click(screen.getByRole("button", { name: "Preview push" }));
    const edges = await screen.findByTestId("lineage-push-edges");
    expect(edges.textContent).toContain("main.sales.orders");
    const planned = screen.getByTestId("lineage-push-planned");
    expect(planned.textContent).toContain("ns_aaaaaaaaaaaa_bbbbbbbbbbbb");
    const call = calls.find((c) => c.url.pathname === lineagePaths.preview(DOMAIN));
    expect(call?.url.searchParams.get("target_system")).toBe("unity_catalog");
    expect(call?.url.searchParams.get("include_inferred")).toBe("false");
    expect(screen.queryByTestId("lineage-push-unavailable")).toBeNull();
  });

  it("drafts an intent through the confirm dialog with no scope in the body", async () => {
    const { impl, calls } = api();
    renderAdmin(<LineagePushPanel domain={DOMAIN} />, impl);
    await userEvent.click(screen.getByRole("button", { name: "Preview push" }));
    await userEvent.click(await screen.findByRole("button", { name: "Propose lineage push" }));
    const dialog = within(await screen.findByTestId("change-confirm-dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Confirm change", hidden: true }));
    await screen.findByTestId("lineage-push-proposed");
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url.pathname).toBe(lineagePaths.drafts(DOMAIN));
    const body = post?.body as Record<string, unknown>;
    expect(body).toEqual({
      target_system: "unity_catalog",
      include_inferred: false,
      idempotency_key: `push-${PREVIEW.export_id ?? ""}`,
    });
  });

  it("says push-back is not available and why", async () => {
    const preview: LineagePreview = {
      ...PREVIEW,
      target_system: "purview",
      planned: [],
      availability: {
        system: "purview",
        available: false,
        reason: "retiring (end of support 2027-11-12)",
      },
    };
    const { impl } = api(preview);
    renderAdmin(<LineagePushPanel domain={DOMAIN} />, impl);
    await userEvent.click(screen.getByRole("button", { name: "Preview push" }));
    const note = await screen.findByTestId("lineage-push-unavailable");
    expect(note.textContent).toBe(
      "Push-back not available for Microsoft Purview: retiring (end of support 2027-11-12).",
    );
  });

  it("explains the disabled reason codes in words", () => {
    expect(unavailableText("unity_catalog", "lineage_push_disabled")).toBe(
      "Push-back not available for Databricks Unity Catalog: lineage push is switched off in this deployment.",
    );
  });

  it("shows an empty state when nothing qualifies", async () => {
    const { impl } = api({ ...PREVIEW, export_id: null, digest: null, edges: [], planned: [] });
    renderAdmin(<LineagePushPanel domain={DOMAIN} />, impl);
    await userEvent.click(screen.getByRole("button", { name: "Preview push" }));
    await screen.findByTestId("lineage-push-empty");
    expect(screen.queryByRole("button", { name: "Propose lineage push" })).toBeNull();
  });

  it("shows the API's refusal", async () => {
    const { impl } = api({
      status: 403,
      body: { detail: "forbidden", reason: "permission_missing" },
    });
    renderAdmin(<LineagePushPanel domain={DOMAIN} />, impl);
    await userEvent.click(screen.getByRole("button", { name: "Preview push" }));
    await waitFor(() => expect(screen.queryByTestId("lineage-push-loading")).toBeNull());
    expect(screen.queryByTestId("lineage-push-edges")).toBeNull();
  });
});
