import { createHash } from "node:crypto";
import type { FeatureMockContext, FeatureMockHandler } from "./context.ts";

/**
 * PRP-83 item 5 mock: the lifecycle routes and the residency report (services/api/openapi.json).
 * SYNTHETIC data only; subject ids typed into a request are never stored, only their digest.
 *
 * - `GET  /api/v1/lifecycle/status` answers the worker mode (`dry_run` by default; the e2e specs
 *   flip it with `POST /api/v1/lifecycle/_mock/mode`), the policy state, queue depth and holds.
 * - `GET|POST /holds`, `DELETE /holds/{id}`: a hold needs at least one selector (else 422).
 * - `GET|POST /requests`: identical pending requests of the same run kind deduplicate; a real
 *   request and a dry run of the same target are separate jobs. A request that a hold covers is
 *   answered with a blocked-by-hold outcome (rule 2). One blocked request is seeded.
 * - `GET /api/v1/admin/platform/residency` answers one domain inside and one outside the list.
 *
 * Only the `admin` persona is allowed; every other persona gets 403 on every route (the forbidden
 * fixture). A missing token is 401.
 */

export const LIFECYCLE_API = "/api/v1/lifecycle";
export const RESIDENCY_API = "/api/v1/admin/platform/residency";
const NOW = "2026-12-20T09:00:00Z";

type Mode = "dry_run" | "execute";
interface Hold {
  hold_id: string;
  reason_code: string;
  target_kind: string | null;
  record_id: string | null;
  subject_ref: string | null;
  data_class: string | null;
  custodians: string[];
  placed_at: string;
}
interface Outcome {
  request_id: string;
  action: string;
  status: string;
  reason: string;
  governing_rule: number | null;
  blocked_by: number | null;
  effect: string;
  verified: boolean;
  dry_run: boolean;
}
interface Request {
  request_id: string;
  action: string;
  state: string;
  dry_run: boolean;
  requested_by: string;
  submitted_at: string;
  updated_at: string | null;
  subject_ref: string | null;
  target_summary: string | null;
  target_kind: string | null;
  data_class: string | null;
  outcome: Outcome | null;
}

let mode: Mode = "dry_run";
let counter = 0;
const holds = new Map<string, Hold>();
const requests: Request[] = [];

export const digest = (subject: string): string =>
  createHash("sha256").update(subject).digest("hex").slice(0, 12);

function seed(): void {
  mode = "dry_run";
  counter = 0;
  holds.clear();
  requests.length = 0;
  const held = digest("synthetic-subject-held");
  holds.set("hold-seed", {
    hold_id: "hold-seed",
    reason_code: "litigation",
    target_kind: null,
    record_id: null,
    subject_ref: held,
    data_class: null,
    custodians: [],
    placed_at: NOW,
  });
  requests.push({
    request_id: "req-seed-blocked",
    action: "erase_subject",
    state: "queued",
    dry_run: false,
    requested_by: "p-seed",
    submitted_at: NOW,
    updated_at: NOW,
    subject_ref: held,
    target_summary: null,
    target_kind: null,
    data_class: null,
    outcome: {
      request_id: "req-seed-blocked",
      action: "erase_subject",
      status: "queued",
      reason: "legal_hold",
      governing_rule: 4,
      blocked_by: 2,
      effect: "none",
      verified: false,
      dry_run: false,
    },
  });
}
seed();

/** Test seam: restores the seeded state. */
export function resetLifecycleMock(): void {
  seed();
}

function send(ctx: FeatureMockContext, status: number, body?: unknown): void {
  ctx.res.writeHead(status, {
    ...(body === undefined ? {} : { "content-type": "application/json" }),
    ...ctx.cors,
  });
  ctx.res.end(body === undefined ? undefined : JSON.stringify(body));
}

async function json(ctx: FeatureMockContext): Promise<Record<string, unknown> | null> {
  try {
    return JSON.parse((await ctx.readBody()) || "{}") as Record<string, unknown>;
  } catch {
    return null;
  }
}

const str = (value: unknown): string | null =>
  typeof value === "string" && value !== "" ? value : null;

async function placeHold(ctx: FeatureMockContext): Promise<void> {
  const body = await json(ctx);
  const reason = str(body?.["reason_code"]);
  const kind = str(body?.["target_kind"]);
  const record = str(body?.["record_id"]);
  const subject = str(body?.["subject_id"]);
  const dataClass = str(body?.["data_class"]);
  if (
    reason === null ||
    (kind === null && record === null && subject === null && dataClass === null)
  ) {
    ctx.problem(422, "invalid_schema", "invalid_hold", "a legal hold needs at least one selector");
    return;
  }
  counter += 1;
  const hold: Hold = {
    hold_id: `hold-${String(counter)}`,
    reason_code: reason,
    target_kind: kind,
    record_id: record,
    subject_ref: subject === null ? null : digest(subject),
    data_class: dataClass,
    custodians: [],
    placed_at: NOW,
  };
  holds.set(hold.hold_id, hold);
  send(ctx, 201, hold);
}

function covered(req: Request): boolean {
  return [...holds.values()].some(
    (h) =>
      (h.subject_ref !== null && h.subject_ref === req.subject_ref) ||
      (h.target_kind !== null && h.target_kind === req.target_kind) ||
      (h.data_class !== null && h.data_class === req.data_class),
  );
}

function outcomeFor(req: Request): Outcome {
  const base = { request_id: req.request_id, action: req.action, governing_rule: 4 };
  if (covered(req)) {
    return {
      ...base,
      status: "queued",
      reason: "legal_hold",
      blocked_by: 2,
      effect: "none",
      verified: false,
      dry_run: req.dry_run || mode === "dry_run",
    };
  }
  if (req.dry_run || mode === "dry_run") {
    return {
      ...base,
      status: "completed",
      reason: `dry_run:would_${req.action === "erase_subject" ? "erase" : req.action}`,
      blocked_by: null,
      effect: "none",
      verified: false,
      dry_run: true,
    };
  }
  const effect =
    req.action === "delete"
      ? "deleted"
      : req.action === "pseudonymize"
        ? "pseudonymized"
        : "mapping_destroyed";
  return {
    ...base,
    status: "completed",
    reason: effect,
    blocked_by: null,
    effect,
    verified: true,
    dry_run: false,
  };
}

async function submit(ctx: FeatureMockContext): Promise<void> {
  const body = await json(ctx);
  const action = str(body?.["action"]);
  const dry = body?.["dry_run"] === true;
  const target = (body?.["target"] ?? null) as Record<string, unknown> | null;
  const subject = str(body?.["subject_id"]);
  const valid =
    action !== null &&
    ["erase_subject", "pseudonymize", "delete", "expire"].includes(action) &&
    (action === "erase_subject"
      ? subject !== null
      : target !== null &&
        str(target["target_kind"]) !== null &&
        str(target["container"]) !== null);
  if (!valid || action === null) {
    ctx.problem(
      422,
      "invalid_schema",
      "invalid_request",
      "the request needs a target or a subject",
    );
    return;
  }
  const kind = target === null ? null : str(target["target_kind"]);
  const key = `${action}|${kind ?? ""}|${str(target?.["container"]) ?? ""}|${str(target?.["record_id"]) ?? ""}|${subject ?? ""}|${String(dry)}`;
  const pending = requests.find((r) => r.state !== "done" && keyOf(r) === key);
  if (pending !== undefined) {
    send(ctx, 202, { request_id: pending.request_id, state: pending.state, deduplicated: true });
    return;
  }
  counter += 1;
  const req: Request = {
    request_id: `req-${String(counter)}`,
    action,
    state: "done",
    dry_run: dry,
    requested_by: "p-e2e",
    submitted_at: NOW,
    updated_at: NOW,
    subject_ref: subject === null ? null : digest(subject),
    target_summary: kind === null ? null : `${kind} in ${str(target?.["container"]) ?? ""}`,
    target_kind: kind,
    data_class: null,
    outcome: null,
  };
  keys.set(req.request_id, key);
  req.outcome = outcomeFor(req);
  req.state = req.outcome.status === "queued" ? "queued" : "done";
  requests.unshift(req);
  send(ctx, 202, { request_id: req.request_id, state: req.state, deduplicated: false });
}

const keys = new Map<string, string>();
const keyOf = (r: Request): string => keys.get(r.request_id) ?? r.request_id;

function residency(): Record<string, unknown> {
  return {
    policy: "enforced",
    approved_regions: ["eastus2", "westus3"],
    invalid_entries: 0,
    domains: [
      {
        domain_id: "commercial:e2e:catalog:domain:finance",
        residency_region: "eastus2",
        within_policy: "true",
      },
      {
        domain_id: "commercial:e2e:catalog:domain:legacy",
        residency_region: "centralus",
        within_policy: "false",
      },
    ],
    content_store: { storage_account: "stnssynthetic", region: null, within_policy: "unknown" },
  };
}

export const handle: FeatureMockHandler = (ctx) => {
  // The registry test passes an empty context; a handler must pass on anything it cannot read.
  const url = (ctx as { url?: URL }).url;
  if (url === undefined) return false;
  const path = url.pathname;
  const lifecycle = path === LIFECYCLE_API || path.startsWith(`${LIFECYCLE_API}/`);
  if (!lifecycle && path !== RESIDENCY_API) return false;
  if (!ctx.authorized) {
    send(ctx, 401, { error: "missing or unrecognised token" });
    return true;
  }
  if (ctx.role !== "admin") {
    ctx.problem(403, "forbidden", "permission_missing", "this needs customer-level access");
    return true;
  }
  const method = ctx.req.method;
  if (path === RESIDENCY_API && method === "GET") {
    send(ctx, 200, residency());
    return true;
  }
  const rest = path.slice(LIFECYCLE_API.length);
  if (rest === "/_mock/mode" && method === "POST") {
    void json(ctx).then((body) => {
      mode = body?.["mode"] === "execute" ? "execute" : "dry_run";
      send(ctx, 200, { mode });
    });
    return true;
  }
  if (rest === "/status" && method === "GET") {
    send(ctx, 200, {
      mode,
      policy_status: "set",
      policy_problem: null,
      policy_version: "synthetic-1",
      queue_depth: requests.filter((r) => r.state !== "done").length,
      active_holds: holds.size,
    });
    return true;
  }
  if (rest === "/holds" && method === "GET") {
    send(ctx, 200, [...holds.values()]);
    return true;
  }
  if (rest === "/holds" && method === "POST") {
    void placeHold(ctx);
    return true;
  }
  const released = /^\/holds\/([^/]+)$/.exec(rest);
  if (released !== null && method === "DELETE") {
    const id = decodeURIComponent(released[1] ?? "");
    if (!holds.delete(id)) ctx.problem(404, "not_found", "hold_not_found", "no such legal hold");
    else send(ctx, 204);
    return true;
  }
  if (rest === "/requests" && method === "GET") {
    // The real view has no target_kind or data_class: those stay inside the mock.
    send(
      ctx,
      200,
      requests.map((r) => ({
        request_id: r.request_id,
        action: r.action,
        state: r.state,
        dry_run: r.dry_run,
        requested_by: r.requested_by,
        submitted_at: r.submitted_at,
        updated_at: r.updated_at,
        subject_ref: r.subject_ref,
        target_summary: r.target_summary,
        outcome: r.outcome,
      })),
    );
    return true;
  }
  if (rest === "/requests" && method === "POST") {
    void submit(ctx);
    return true;
  }
  ctx.problem(404, "not_found", undefined, "no such lifecycle route");
  return true;
};
