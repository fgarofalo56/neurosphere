import { beforeEach, describe, expect, it } from "vitest";
import { digest, handle, resetLifecycleMock } from "./admin-lifecycle.ts";
import type { FeatureMockContext } from "./context.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Body = any;

interface Reply {
  readonly handled: boolean;
  readonly status: number;
  readonly body: Body;
  readonly text: string;
}

async function call(
  method: string,
  path: string,
  opts: { role?: string | undefined; body?: unknown; authorized?: boolean } = {},
): Promise<Reply> {
  let status = 0;
  let text = "";
  let done: () => void = () => undefined;
  const finished = new Promise<void>((resolve) => {
    done = resolve;
  });
  const ctx = {
    req: { method, headers: {} },
    res: {
      writeHead: (s: number) => {
        status = s;
      },
      end: (t: string | undefined) => {
        text = t ?? "";
        done();
      },
    },
    url: new URL(`http://mock${path}`),
    cors: {},
    readBody: () => Promise.resolve(opts.body === undefined ? "" : JSON.stringify(opts.body)),
    authorized: opts.authorized ?? true,
    role: "role" in opts ? opts.role : "admin",
    correlationId: "corr-test",
    problem: (s: number, code: string, reason: string | undefined, detail: string) => {
      status = s;
      text = JSON.stringify({ status: s, code, reason, detail });
      done();
    },
  } as unknown as FeatureMockContext;
  const handled = handle(ctx);
  if (handled) await finished;
  const parse = (): Body => {
    try {
      return JSON.parse(text);
    } catch {
      return {};
    }
  };
  return { handled, status, body: parse(), text };
}

const L = "/api/v1/lifecycle";
const SUBJECT = "synthetic-subject-x";

beforeEach(resetLifecycleMock);

describe("admin lifecycle mock", () => {
  it("passes on paths it does not own and on an empty context", async () => {
    expect(handle({} as unknown as FeatureMockContext)).toBe(false);
    expect((await call("GET", "/api/v1/catalog/entities")).handled).toBe(false);
  });

  it("answers 401 without a token and 403 for every non-admin persona", async () => {
    expect((await call("GET", `${L}/status`, { authorized: false })).status).toBe(401);
    for (const path of [
      `${L}/status`,
      `${L}/holds`,
      `${L}/requests`,
      "/api/v1/admin/platform/residency",
    ]) {
      expect((await call("GET", path, { role: "viewer" })).status).toBe(403);
    }
  });

  it("starts in dry run and can be flipped to execute for a spec", async () => {
    expect((await call("GET", `${L}/status`)).body.mode).toBe("dry_run");
    await call("POST", `${L}/_mock/mode`, { body: { mode: "execute" } });
    expect((await call("GET", `${L}/status`)).body.mode).toBe("execute");
  });

  it("refuses a hold with no selector and holds only the subject digest", async () => {
    expect((await call("POST", `${L}/holds`, { body: { reason_code: "x" } })).status).toBe(422);
    const placed = await call("POST", `${L}/holds`, {
      body: { reason_code: "litigation", subject_id: SUBJECT },
    });
    expect(placed.status).toBe(201);
    expect(placed.body.subject_ref).toBe(digest(SUBJECT));
    expect(placed.text).not.toContain(SUBJECT);
    expect((await call("DELETE", `${L}/holds/${placed.body.hold_id as string}`)).status).toBe(204);
  });

  it("keeps a real request and a dry run of the same target as separate jobs", async () => {
    const hold = await call("POST", `${L}/holds`, {
      body: { reason_code: "litigation", target_kind: "interaction" },
    });
    expect(hold.status).toBe(201);
    const target = { target_kind: "interaction", container: "interactions", record_id: "r1" };
    const dry = await call("POST", `${L}/requests`, {
      body: { action: "delete", target, dry_run: true },
    });
    const real = await call("POST", `${L}/requests`, {
      body: { action: "delete", target, dry_run: false },
    });
    const again = await call("POST", `${L}/requests`, {
      body: { action: "delete", target, dry_run: false },
    });
    expect(dry.body.deduplicated).toBe(false);
    expect(real.body.deduplicated).toBe(false);
    expect(real.body.request_id).not.toBe(dry.body.request_id);
    expect(again.body.deduplicated).toBe(true);
  });

  it("answers a blocked-by-hold outcome and never returns a subject id or record id", async () => {
    const listed = await call("GET", `${L}/requests`);
    expect(listed.body[0].outcome.blocked_by).toBe(2);
    expect(listed.text).not.toContain("synthetic-subject-held");
    const target = { target_kind: "catalog", container: "c", record_id: "secret-record-id" };
    await call("POST", `${L}/requests`, { body: { action: "delete", target, dry_run: true } });
    expect((await call("GET", `${L}/requests`)).text).not.toContain("secret-record-id");
  });

  it("reports one domain inside and one outside the approved regions", async () => {
    const report = (await call("GET", "/api/v1/admin/platform/residency")).body;
    expect(report.domains.map((d: { within_policy: string }) => d.within_policy)).toEqual([
      "true",
      "false",
    ]);
  });
});
