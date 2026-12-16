import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import ts from "typescript";
import { describe, expect, it, vi } from "vitest";

// These tests parse every source file; a loaded machine or CI shard exceeds the 5 s default.
vi.setConfig({ testTimeout: 30_000 });

/**
 * PRP-28 items 4-7: feature and app pages use Fluent controls, never native form controls.
 * The scan walks the TypeScript AST (JsxOpeningElement and JsxSelfClosingElement tag names), so
 * multi-line tags are found and no HTML is parsed with a regular expression.
 */

const NATIVE_TAGS: ReadonlySet<string> = new Set(["input", "select", "button", "textarea"]);

// Anchored on this file (frontend/tests/static), not on the process cwd. import.meta.url is a
// jsdom URL under this environment and cannot go through fileURLToPath; dirname is the same anchor.
const FRONTEND_ROOT = resolve(import.meta.dirname, "..", "..");
const SCAN_DIRS = ["src/features", "src/app"];

/** One allowed native control: file (posix, relative to `frontend/`), tag and exact count. */
interface Allowed {
  readonly file: string;
  readonly tag: string;
  readonly count: number;
  readonly reason: string;
}

const ALLOWLIST: readonly Allowed[] = [
  {
    file: "src/app/ErrorBoundary.tsx",
    tag: "button",
    count: 1,
    reason:
      'crash fallback "Try again" button; kept native and dependency-free so the fallback still renders when the Fluent provider or theme is what failed',
  },
  {
    file: "src/features/map-table/MapGrid.tsx",
    tag: "button",
    count: 1,
    reason:
      'native "Load more in <parent>" button inside a PRP-18 treegrid cell; kept native for the treegrid roving-focus keyboard model',
  },
];

function findNativeControls(source: string, fileName = "fixture.tsx"): string[] {
  const sf = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const visit = (node: ts.Node): void => {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName.getText(sf);
      if (NATIVE_TAGS.has(tag)) found.push(tag);
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

/** `document.createElement("button")` and `createElement("input", ...)` in plain .ts or .tsx. */
function findCreatedControls(source: string, fileName = "fixture.ts"): string[] {
  const sf = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
  const found: string[] = [];
  const visit = (node: ts.Node): void => {
    if (ts.isCallExpression(node)) {
      const callee = node.expression;
      const name = ts.isPropertyAccessExpression(callee)
        ? callee.name.text
        : ts.isIdentifier(callee)
          ? callee.text
          : "";
      const first = node.arguments[0];
      if (
        name === "createElement" &&
        first !== undefined &&
        ts.isStringLiteralLike(first) &&
        NATIVE_TAGS.has(first.text)
      ) {
        found.push(first.text);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

function isTsSource(path: string): boolean {
  return /\.tsx?$/.test(path) && !/\.(test|spec)\.tsx?$/.test(path) && !path.includes("__tests__");
}

function isScanned(path: string): boolean {
  return path.endsWith(".tsx") && !/\.(test|spec)\.tsx$/.test(path) && !path.includes("__tests__");
}

function listFiles(dir: string, accept: (path: string) => boolean = isScanned): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name === "__tests__" || name === "__fixtures__" || name === "node_modules") continue;
      out.push(...listFiles(full, accept));
    } else if (accept(full)) {
      out.push(full);
    }
  }
  return out;
}

function scanTree(): Map<string, Map<string, number>> {
  const byFile = new Map<string, Map<string, number>>();
  for (const dir of SCAN_DIRS) {
    for (const file of listFiles(join(FRONTEND_ROOT, dir))) {
      const tags = findNativeControls(readFileSync(file, "utf8"), file);
      if (tags.length === 0) continue;
      const counts = new Map<string, number>();
      for (const tag of tags) counts.set(tag, (counts.get(tag) ?? 0) + 1);
      byFile.set(relative(FRONTEND_ROOT, file).split(sep).join("/"), counts);
    }
  }
  return byFile;
}

describe("no native form controls in features and app", () => {
  it("scanner finds a multi-line <button> and the other native tags", () => {
    const src = [
      "export const A = () => (",
      "  <div>",
      "    <button",
      '      type="button"',
      "      onClick={() => undefined}",
      "    >",
      "      go",
      "    </button>",
      '    <input value="x" readOnly />',
      "    <select><option>a</option></select>",
      "    <textarea />",
      "    <Button>fluent</Button>",
      "  </div>",
      ");",
    ].join("\n");
    expect(findNativeControls(src).sort()).toEqual(["button", "input", "select", "textarea"]);
  });

  it("scanner ignores Fluent components and tags named in strings or comments", () => {
    const src = [
      'const s = "<button>";',
      "// <input />",
      "export const A = () => <Input><Button>x</Button></Input>;",
    ].join("\n");
    expect(findNativeControls(src)).toEqual([]);
  });

  it("scans real files (guards against an empty walk)", () => {
    expect(listFiles(join(FRONTEND_ROOT, "src/features")).length).toBeGreaterThan(10);
    expect(listFiles(join(FRONTEND_ROOT, "src/app")).length).toBeGreaterThan(3);
  });

  it("finds only the allowlisted native controls, by file, tag and count", () => {
    const actual = new Map<string, number>();
    for (const [file, counts] of scanTree()) {
      for (const [tag, n] of counts) actual.set(`${file}::${tag}`, n);
    }
    const allowed = new Map(ALLOWLIST.map((a) => [`${a.file}::${a.tag}`, a.count]));
    expect(Object.fromEntries(actual)).toEqual(Object.fromEntries(allowed));
  });

  it("scanner finds createElement of a native control and nothing else", () => {
    const src = [
      'const a = document.createElement("button");',
      'const b = React.createElement("input", { value: 1 });',
      'const c = createElement("textarea");',
      'const d = document.createElement("div");',
      "const e = createElement(Button);",
    ].join("\n");
    expect(findCreatedControls(src).sort()).toEqual(["button", "input", "textarea"]);
  });

  it("creates no native control through createElement in features or app", () => {
    const offenders: string[] = [];
    for (const dir of SCAN_DIRS) {
      for (const file of listFiles(join(FRONTEND_ROOT, dir), isTsSource)) {
        const tags = findCreatedControls(readFileSync(file, "utf8"), file);
        if (tags.length > 0) {
          offenders.push(`${relative(FRONTEND_ROOT, file).split(sep).join("/")}: ${tags.join()}`);
        }
      }
    }
    expect(offenders).toEqual([]);
  });

  it("documents a reason for every allowlist entry", () => {
    for (const entry of ALLOWLIST) expect(entry.reason.length).toBeGreaterThan(20);
  });
});
