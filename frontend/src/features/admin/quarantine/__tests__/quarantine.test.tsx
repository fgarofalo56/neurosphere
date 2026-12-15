import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import {
  fakeFetch,
  pageCalls,
  problem,
  renderAdmin,
  stubResizeObserver,
} from "../../shared/test-support";
import type { FakeReply } from "../../shared/test-support";
import { ADMIN_AREAS } from "../../shared/areas";
import { adminCoreRoutes } from "../../routes";
import { QuarantinePage } from "../QuarantinePage";
import { ADMIN_QUARANTINE_ROUTE, quarantinePaths } from "../paths";
import { REASON_TEXT } from "../strings";
import { QUARANTINE_REASONS, type QuarantineItem, type QuarantineRecord } from "../types";

beforeAll(stubResizeObserver);
afterEach(cleanup);

const ID_A = "a".repeat(64);
const ID_B = "b".repeat(64);
const ID_C = "c".repeat(64);
const SHA = "e".repeat(64);

function item(over: Partial<QuarantineItem> = {}): QuarantineItem {
  return {
    doc_id: ID_A,
    reason: "invalid_schema",
    attempts: 1,
    quarantined_at: "2026-12-02T09:30:00Z",
    source_id: "src-synthetic",
    event_id: "evt-synthetic-1",
    replayed: false,
    ...over,
  };
}

function record(over: Partial<QuarantineRecord> = {}): QuarantineRecord {
  return {
    ...item(),
    partition_id: "0",
    offset: "42",
    sequence_number: 7,
    enqueued_time: "2026-12-02T09:29:59Z",
    customer_id: "cust-synthetic",
    payload: { event_id: "evt-synthetic-1", markup: "<b>text</b>" },
    payload_sha256: null,
    payload_bytes: null,
    ...over,
  };
}

interface Opts {
  readonly page?: unknown;
  readonly pages?: Record<string, unknown>;
  readonly listError?: FakeReply;
  readonly detail?: unknown;
  readonly detailError?: FakeReply;
}

function api(opts: Opts) {
  return fakeFetch((req) => {
    const path = req.url.pathname;
    if (path === quarantinePaths.list()) {
      if (opts.listError !== undefined) return opts.listError;
      const cursor = req.url.searchParams.get("cursor");
      if (cursor !== null && opts.pages?.[cursor] !== undefined) {
        return { body: opts.pages[cursor] };
      }
      return {
        body: opts.page ?? {
          items: [item(), item({ doc_id: ID_B, reason: "invalid_wire" })],
          next_cursor: null,
          truncated: false,
        },
      };
    }
    if (path.startsWith(`${quarantinePaths.list()}/`)) {
      if (opts.detailError !== undefined) return opts.detailError;
      return { body: opts.detail ?? record() };
    }
    return undefined;
  });
}

describe("QuarantinePage", () => {
  it("lists records with the reason and its one-line meaning", async () => {
    const { impl, calls } = api({});
    renderAdmin(<QuarantinePage />, impl);
    const rows = await screen.findAllByTestId("quarantine-row");
    expect(rows).toHaveLength(2);
    const first = within(rows[0] as HTMLElement);
    expect(first.getByText("invalid_schema")).toBeInTheDocument();
    expect(first.getByText(REASON_TEXT.invalid_schema)).toBeInTheDocument();
    expect(first.getByText("src-synthetic")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText(REASON_TEXT.invalid_wire)).toBeInTheDocument();
    // Read-only: every request is a GET.
    expect(calls.every((c) => c.method === "GET")).toBe(true);
    expect(pageCalls(calls)[0]?.url.searchParams.get("limit")).toBe("50");
  });

  it("explains every reason in the closed set", async () => {
    const { impl } = api({});
    renderAdmin(<QuarantinePage />, impl);
    const guide = await screen.findByTestId("quarantine-reason-guide");
    for (const code of QUARANTINE_REASONS) {
      expect(within(guide).getByText(code)).toBeInTheDocument();
      expect(within(guide).getByText(REASON_TEXT[code])).toBeInTheDocument();
    }
  });

  it("states that replay is a CLI action and offers no replay button", async () => {
    const { impl } = api({});
    renderAdmin(<QuarantinePage />, impl);
    await screen.findAllByTestId("quarantine-row");
    expect(screen.getByTestId("quarantine-replay-cli-note")).toHaveTextContent("command-line");
    expect(screen.queryByRole("button", { name: /replay/i })).toBeNull();
  });

  it("sends the reason and date filters, then clears them", async () => {
    const { impl, calls } = api({});
    renderAdmin(<QuarantinePage />, impl);
    await screen.findAllByTestId("quarantine-row");
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "invalid_wire" } });
    fireEvent.change(screen.getByLabelText("Quarantined on (UTC date)"), {
      target: { value: "2026-12-02" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => {
      const last = calls[calls.length - 1];
      expect(last?.url.searchParams.get("reason")).toBe("invalid_wire");
      expect(last?.url.searchParams.get("date")).toBe("2026-12-02");
    });
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => {
      const last = calls[calls.length - 1];
      expect(last?.url.searchParams.has("reason")).toBe(false);
      expect(last?.url.searchParams.has("date")).toBe(false);
    });
  });

  it("refuses a date that is not YYYY-MM-DD without calling the API", async () => {
    const { impl, calls } = api({});
    renderAdmin(<QuarantinePage />, impl);
    await screen.findAllByTestId("quarantine-row");
    const before = calls.length;
    fireEvent.change(screen.getByLabelText("Quarantined on (UTC date)"), {
      target: { value: "12/02/2026" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(await screen.findByText("Enter the date as YYYY-MM-DD.")).toBeInTheDocument();
    expect(calls.length).toBe(before);
  });

  it("pages with the cursor, forward and back", async () => {
    const { impl, calls } = api({
      page: { items: [item()], next_cursor: ID_B, truncated: false },
      pages: {
        [ID_B]: {
          items: [item({ doc_id: ID_C, event_id: "evt-page-2" })],
          next_cursor: null,
          truncated: false,
        },
      },
    });
    renderAdmin(<QuarantinePage />, impl);
    await screen.findAllByTestId("quarantine-row");
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("evt-page-2")).toBeInTheDocument();
    expect(calls.some((c) => c.url.searchParams.get("cursor") === ID_B)).toBe(true);
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(screen.getByTestId("quarantine-page-number")).toHaveTextContent("Page 2");
    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(await screen.findByText("evt-synthetic-1")).toBeInTheDocument();
  });

  it("shows a visible notice when the scan was truncated", async () => {
    const { impl } = api({ page: { items: [item()], next_cursor: null, truncated: true } });
    renderAdmin(<QuarantinePage />, impl);
    expect(await screen.findByTestId("quarantine-truncated")).toHaveTextContent("scan stopped");
  });

  it("shows no truncated notice when the scan completed", async () => {
    const { impl } = api({});
    renderAdmin(<QuarantinePage />, impl);
    await screen.findAllByTestId("quarantine-row");
    expect(screen.queryByTestId("quarantine-truncated")).toBeNull();
  });

  it("shows an empty state", async () => {
    const { impl } = api({ page: { items: [], next_cursor: null, truncated: false } });
    renderAdmin(<QuarantinePage />, impl);
    expect(await screen.findByTestId("empty-state")).toHaveTextContent("No quarantined records");
    expect(screen.queryByTestId("quarantine-row")).toBeNull();
  });

  it("opens the detail with the payload as formatted text, never as markup", async () => {
    const { impl, calls } = api({});
    renderAdmin(<QuarantinePage />, impl);
    fireEvent.click(await screen.findByRole("button", { name: `View ${ID_A}` }));
    const detail = await screen.findByTestId("quarantine-detail");
    const payload = within(detail).getByTestId("quarantine-payload");
    expect(payload.textContent).toContain('"markup": "<b>text</b>"');
    expect(payload.querySelector("b")).toBeNull();
    expect(within(detail).getByText("cust-synthetic")).toBeInTheDocument();
    expect(within(detail).getByText(REASON_TEXT.invalid_schema)).toBeInTheDocument();
    expect(calls.some((c) => c.url.pathname === quarantinePaths.record(ID_A))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Close detail" }));
    await waitFor(() => expect(screen.queryByTestId("quarantine-detail")).toBeNull());
  });

  it("shows the replay command text for the record", async () => {
    const { impl } = api({});
    renderAdmin(<QuarantinePage />, impl);
    fireEvent.click(await screen.findByRole("button", { name: `View ${ID_A}` }));
    expect(await screen.findByTestId("quarantine-replay-command")).toHaveTextContent(
      `python scripts/replay/replay.py replay --id ${ID_A}`,
    );
    expect(screen.getByTestId("quarantine-replay-dry-run")).toHaveTextContent("--dry-run");
  });

  it("shows the hash and size when the payload was not kept", async () => {
    const { impl } = api({
      detail: record({ payload: null, payload_sha256: SHA, payload_bytes: 2048 }),
    });
    renderAdmin(<QuarantinePage />, impl);
    fireEvent.click(await screen.findByRole("button", { name: `View ${ID_A}` }));
    expect(await screen.findByTestId("quarantine-sha256")).toHaveTextContent(SHA);
    expect(screen.getByTestId("quarantine-size")).toHaveTextContent("2048 bytes");
    expect(screen.queryByTestId("quarantine-payload")).toBeNull();
  });

  it("shows a not-found line for a missing record", async () => {
    const { impl } = api({
      detailError: {
        status: 404,
        body: {
          code: "not_found",
          reason: "quarantine_record_not_found",
          title: "quarantine record not found",
          status: 404,
          retryable: false,
          correlation_id: "corr-test",
        },
      },
    });
    renderAdmin(<QuarantinePage />, impl);
    fireEvent.click(await screen.findByRole("button", { name: `View ${ID_A}` }));
    expect(await screen.findByTestId("quarantine-record-not-found")).toBeInTheDocument();
  });

  it("shows the forbidden state when the API denies the page", async () => {
    const { impl } = api({ listError: problem(403, "forbidden", "customer_scope_required") });
    renderAdmin(<QuarantinePage />, impl);
    expect(await screen.findByTestId("forbidden-state")).toBeInTheDocument();
    expect(screen.queryByTestId("quarantine-row")).toBeNull();
  });

  it("shows the not-set-up state for a 503 quarantine_unconfigured", async () => {
    const { impl } = api({
      listError: {
        status: 503,
        body: {
          code: "dependency_transient",
          reason: "quarantine_unconfigured",
          title: "the quarantine store is not configured",
          status: 503,
          retryable: false,
          correlation_id: "corr-test",
        },
      },
    });
    renderAdmin(<QuarantinePage />, impl);
    expect(await screen.findByTestId("quarantine-not-configured")).toHaveTextContent("not set up");
    expect(screen.queryByTestId("unavailable-state")).toBeNull();
  });

  it("shows the unavailable state for any other failure", async () => {
    const { impl } = api({ listError: problem(500, "dependency_transient", "boom") });
    renderAdmin(<QuarantinePage />, impl);
    expect(await screen.findByTestId("unavailable-state")).toBeInTheDocument();
  });

  it("is registered as an admin area and route", () => {
    expect(ADMIN_AREAS.some((a) => a.to === `/${ADMIN_QUARANTINE_ROUTE}`)).toBe(true);
    expect(adminCoreRoutes.some((r) => r.path === ADMIN_QUARANTINE_ROUTE)).toBe(true);
  });
});
