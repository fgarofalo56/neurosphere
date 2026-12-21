import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-134 item 6: chargeback and showback mock (SYNTHETIC numbers only). Imitates
 * services/api/neurosphere_api/finops/chargeback/router.py:
 *
 * - `GET /api/v1/finops/chargeback/domains/{d}/cost-centers` answers cost-center rows with an
 *   unallocated row, an allocation coverage and a by-agent usage table (cost is null there);
 *   `mode=chargeback` adds a `pending_invoice` block and keeps only invoiced amounts;
 * - `.../cost-centers/export` answers CSV or JSON text (not for the viewer persona);
 * - a domain the caller cannot read is 403 (the same answer for an unknown domain).
 *
 * The cost center names are invented. Money is a decimal string; unknown is null.
 */

const PATH = /^\/api\/v1\/finops\/chargeback\/domains\/([^/]+)\/cost-centers(\/export)?$/;

function row(
  name: string | null,
  est: string | null,
  inv: string | null,
  counts: { entries: number; known: number; unresolved?: number },
) {
  const unresolved = counts.unresolved ?? 0;
  return {
    cost_center: name,
    unallocated: name === null,
    estimated_amount: est,
    estimated_entry_count: est === null ? 0 : counts.known,
    invoiced_amount: inv,
    invoiced_entry_count: inv === null ? 0 : counts.known,
    entry_count: counts.entries,
    known_count: counts.known,
    unresolved_count: unresolved,
    unknown_count: counts.entries - counts.known - unresolved,
    coverage: counts.entries === 0 ? null : counts.known / counts.entries,
    complete: counts.known === counts.entries,
    conflicting_or_missing_count: name === null ? counts.entries : null,
  };
}

function report(domain: string, mode: string, currency: string, from: string, to: string) {
  const chargeback = mode === "chargeback";
  const rows = chargeback
    ? [
        row("cc-100", null, "420.500000000000", { entries: 30, known: 30 }),
        row("cc-200", null, "180.250000000000", { entries: 12, known: 12 }),
        row(null, null, "90.000000000000", { entries: 6, known: 6 }),
      ]
    : [
        row("cc-100", "310.500000000000", "420.500000000000", { entries: 40, known: 40 }),
        row("cc-200", "95.000000000000", "180.250000000000", {
          entries: 15,
          known: 14,
          unresolved: 1,
        }),
        row(null, "40.000000000000", "90.000000000000", { entries: 10, known: 10 }),
      ];
  const totals = chargeback
    ? row(null, null, "690.750000000000", { entries: 48, known: 48 })
    : row(null, "445.500000000000", "690.750000000000", { entries: 65, known: 64, unresolved: 1 });
  return {
    domain_id: domain,
    generated_at: "2026-12-21T09:00:00.000000Z",
    mode: chargeback ? "chargeback" : "showback",
    currency,
    basis: chargeback
      ? "Chargeback: only entries whose authoritative amount is invoiced and whose billing period has ended, grouped by cost center."
      : "Showback: every ledger entry of the domain in the window, grouped by the cost center the entry carries.",
    window_start: `${from}T00:00:00.000000Z`,
    window_end: `${to}T00:00:00.000000Z`,
    rows,
    totals: {
      ...totals,
      cost_center: null,
      unallocated: false,
      conflicting_or_missing_count: null,
    },
    allocation_coverage: chargeback ? 0.869565 : 0.884615,
    pending_invoice: chargeback
      ? {
          entry_count: 17,
          estimated_entry_count: 15,
          estimated_amount: "445.500000000000",
          period_open_count: 1,
          period_unknown_count: 0,
          no_amount_count: 1,
        }
      : null,
    other_currencies: {},
    unallocated_note:
      "No cost center, or the observations of the entry name different cost centers. The ledger stores one value for both cases, so they cannot be told apart here.",
    scanned: 65,
    cap: 50000,
    truncated: false,
    complete: false,
    agents: {
      available: true,
      reason: null,
      basis:
        "Usage per agent from the hourly aggregates, last 14 days of the window at most: event count and known token counts. Cost is not available per agent, so it is not shown, and this table is not split by cost center.",
      window_start: `${from}T00:00:00.000000Z`,
      window_end: `${to}T00:00:00.000000Z`,
      rows: [
        {
          agent_id: "commercial:e2e:foundry:agent:support-bot",
          event_count: 412,
          input_tokens: 120000,
          output_tokens: 48000,
          cost: null,
        },
        {
          agent_id: "commercial:e2e:otlp:agent:resolved-bot",
          event_count: 97,
          input_tokens: null,
          output_tokens: null,
          cost: null,
        },
      ],
      truncated: false,
    },
  };
}

function exportBody(format: string, data: ReturnType<typeof report>): string {
  if (format === "json") return JSON.stringify(data);
  const head = "cost_center,unallocated,mode,currency,estimated_amount,invoiced_amount";
  const lines = data.rows.map(
    (r) =>
      `${r.unallocated ? "unallocated" : r.cost_center},${r.unallocated},${data.mode},${data.currency},${r.estimated_amount ?? ""},${r.invoiced_amount ?? ""}`,
  );
  return [head, ...lines].join("\r\n") + "\r\n";
}

function send(ctx: FeatureMockContext, body: string, type: string): void {
  ctx.res.writeHead(200, { "content-type": type, ...ctx.cors });
  ctx.res.end(body);
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test calls every handler with an empty object: nothing to answer then.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const m = PATH.exec(url.pathname);
  if (m === null || ctx.req.method !== "GET") return false;
  if (!ctx.authorized) {
    ctx.res.writeHead(401, { "content-type": "application/problem+json", ...ctx.cors });
    ctx.res.end(JSON.stringify({ error: "missing or unrecognised token" }));
    return true;
  }
  const domain = decodeURIComponent(m[1] ?? "");
  if (!ctx.readableDomains.includes(domain)) {
    ctx.forbidden();
    return true;
  }
  const params = url.searchParams;
  const currency = params.get("currency") ?? "USD";
  const mode = params.get("mode") ?? "showback";
  if (!/^[A-Z]{3}$/.test(currency) || (mode !== "showback" && mode !== "chargeback")) {
    ctx.problem(
      422,
      "invalid_request",
      undefined,
      "currency ISO 4217; mode showback or chargeback",
    );
    return true;
  }
  const data = report(
    domain,
    mode,
    currency,
    params.get("from") ?? "2026-11-22",
    params.get("to") ?? "2026-12-21",
  );
  if (m[2] === undefined) {
    send(ctx, JSON.stringify(data), "application/json");
    return true;
  }
  if (ctx.role === "viewer") {
    ctx.forbidden();
    return true;
  }
  const format = params.get("format") ?? "csv";
  send(ctx, exportBody(format, data), format === "json" ? "application/json" : "text/csv");
  return true;
};
