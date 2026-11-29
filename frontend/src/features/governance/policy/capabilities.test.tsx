/// <reference types="vite/client" />
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { QueryProvider, createApiClient } from "../../../api";
import {
  ENFORCEMENT_POINTS,
  POINT_CAPABILITIES,
  SDK_STATEMENT,
  UNKNOWN_POINT_STATEMENT,
  canBlock,
  capabilityText,
  isEnforcementPoint,
  usePointCapabilities,
} from "./capabilities";
import type { EnforcementPoint } from "./types";

// Read as text through Vite (the app tsconfig has no node types); paths are from this file.
const PYTHON_TABLE = import.meta.glob(
  "../../../../../packages/core/neurosphere_core/governance/policy/capabilities.py",
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;
const BINDING_SCHEMA = import.meta.glob(
  "../../../../../packages/contracts/schemas/policy/v1/enforcement-binding.schema.json",
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;

function only(files: Record<string, string>): string {
  const [first, ...rest] = Object.values(files);
  if (first === undefined || rest.length > 0) throw new Error("expected exactly one file");
  return first;
}

/** Compile-time pin: every member of the `EnforcementPoint` union is a key, and only those. */
const EXHAUSTIVE: Record<EnforcementPoint, true> = {
  gateway: true,
  tool_call: true,
  mcp_server: true,
  mcp_client: true,
  sdk: true,
  budget: true,
  registration: true,
};

function pythonTable(): Map<string, boolean> {
  const source = only(PYTHON_TABLE);
  const found = new Map<string, boolean>();
  const entry = /"(\w+)": PointCapability\(\s*can_block=(True|False)/g;
  for (const match of source.matchAll(entry)) found.set(match[1] ?? "", match[2] === "True");
  return found;
}

describe("point capabilities", () => {
  it("pins the point list to the EnforcementPoint union", () => {
    expect([...ENFORCEMENT_POINTS].sort()).toEqual(Object.keys(EXHAUSTIVE).sort());
    expect(Object.keys(POINT_CAPABILITIES).sort()).toEqual(Object.keys(EXHAUSTIVE).sort());
  });

  it("pins the point list to the contract JSON schema enum", () => {
    const schema = JSON.parse(only(BINDING_SCHEMA)) as {
      $defs?: Record<string, { enum?: string[] }>;
      definitions?: Record<string, { enum?: string[] }>;
    };
    const defs = schema.$defs ?? schema.definitions ?? {};
    const options = defs["enforcement_point"]?.enum ?? [];
    expect([...options].sort()).toEqual([...ENFORCEMENT_POINTS].sort());
  });

  it("mirrors the Python ENFORCEMENT_POINT_CAPABILITIES points and can_block flags", () => {
    const python = pythonTable();
    expect([...python.keys()].sort()).toEqual([...ENFORCEMENT_POINTS].sort());
    for (const point of ENFORCEMENT_POINTS) {
      expect(POINT_CAPABILITIES[point].can_block, point).toBe(python.get(point));
    }
  });

  it("reads the sdk point as cooperative, not a control, whatever a table says", () => {
    expect(capabilityText("sdk")).toBe(SDK_STATEMENT);
    expect(capabilityText("sdk")).toContain("cooperative, not a control");
    const lying = { sdk: { can_block: true, what_it_blocks: "Everything.", owning_prp: "x" } };
    expect(capabilityText("sdk", lying)).toContain("cooperative, not a control");
    expect(canBlock("sdk", lying)).toBe(false);
  });

  it("says what a blocking point blocks and what a non-blocking one does not", () => {
    expect(capabilityText("gateway")).toMatch(/^Can block: Only model traffic/);
    expect(capabilityText("budget")).toMatch(/^Cannot block: Nothing automatically/);
    expect(canBlock("gateway")).toBe(true);
    expect(canBlock("budget")).toBe(false);
  });

  it("claims nothing for a point it does not know", () => {
    expect(capabilityText("future_point")).toBe(UNKNOWN_POINT_STATEMENT);
    expect(canBlock("future_point")).toBe(false);
    expect(isEnforcementPoint("future_point")).toBe(false);
    expect(isEnforcementPoint("gateway")).toBe(true);
  });
});

function wrapperFor(response: () => Response): (props: { children: ReactNode }) => ReactNode {
  const client = createApiClient({
    baseUrl: "http://api.test",
    getToken: () => Promise.resolve("t"),
    fetchImpl: (() => Promise.resolve(response())) as typeof fetch,
    maxRetries: 0,
  });
  return ({ children }) => <QueryProvider client={client}>{children}</QueryProvider>;
}

describe("usePointCapabilities", () => {
  it("falls back to the mirror while loading and when the status read fails", async () => {
    const wrapper = wrapperFor(
      () => new Response(JSON.stringify({ code: "forbidden" }), { status: 403 }),
    );
    const { result } = renderHook(() => usePointCapabilities(), { wrapper });
    expect(result.current.source).toBe("fallback");
    expect(result.current.table).toBe(POINT_CAPABILITIES);
    await new Promise((r) => setTimeout(r, 20));
    expect(result.current.source).toBe("fallback");
  });

  it("prefers the server table once /status answers", async () => {
    const points = [
      {
        point: "gateway",
        can_block: false,
        what_it_blocks: "Server wording.",
        owning_prp: "PRP-112",
      },
    ];
    const wrapper = wrapperFor(
      () =>
        new Response(JSON.stringify({ rule_kinds: [], runs: [], runs_truncated: false, points }), {
          status: 200,
        }),
    );
    const { result } = renderHook(() => usePointCapabilities(), { wrapper });
    await waitFor(() => expect(result.current.source).toBe("server"));
    expect(capabilityText("gateway", result.current.table)).toBe("Cannot block: Server wording.");
  });
});
