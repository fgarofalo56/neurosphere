import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import ts from "typescript";
import { describe, expect, it, vi } from "vitest";

// These tests parse every source file; a loaded machine or CI shard exceeds the 5 s default.
vi.setConfig({ testTimeout: 30_000 });

/**
 * PRP-142: there is one set of pages. No file under `src/features/` reads the layout, except the
 * layout homes in `src/features/overview/homes/`. Pages get density and typography through the
 * design-system primitives, never by branching on the layout id. The scan walks the TypeScript
 * AST (identifiers, import specifiers, string literals), modelled on no-native-controls.test.ts.
 */

const FRONTEND_ROOT = resolve(import.meta.dirname, "..", "..");
const SCAN_DIR = "src/features";
/** The only folder under features/ allowed to read the layout. */
const ALLOWED_PREFIX = "src/features/overview/homes/";

/** Names that read or name the layout. */
const LAYOUT_NAMES: ReadonlySet<string> = new Set([
  "useUiLayout",
  "UiLayoutContext",
  "layoutId",
  "LayoutId",
  "getUiLayout",
  "isLayoutId",
  "UI_LAYOUTS",
  "UI_LAYOUT_IDS",
  "DEFAULT_LAYOUT_ID",
  "selectableLayoutIds",
  "getLayoutModule",
  "LAYOUT_MODULES",
  "uiLayout",
]);

/** Import specifiers of the layout layer (design-system/layouts and app/layouts). */
const LAYOUT_SPECIFIER = /(^|\/)(design-system\/layouts|app\/layouts|layouts\/registry)(\/|$)/;

/** String literals that read the layout from the DOM. */
const LAYOUT_STRINGS = /data-ui-layout|\[data-ui-layout/;

/** Every place `source` reads the layout, as short descriptions. */
function findLayoutReads(source: string, fileName = "fixture.tsx"): string[] {
  const kind = fileName.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const sf = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true, kind);
  const found: string[] = [];
  const visit = (node: ts.Node): void => {
    if (ts.isIdentifier(node) && LAYOUT_NAMES.has(node.text)) {
      found.push(`name ${node.text}`);
    } else if (ts.isStringLiteralLike(node)) {
      const parent = node.parent;
      const isSpecifier =
        (ts.isImportDeclaration(parent) || ts.isExportDeclaration(parent)) &&
        parent.moduleSpecifier === node;
      const isDynamic =
        ts.isCallExpression(parent) && parent.expression.kind === ts.SyntaxKind.ImportKeyword;
      if ((isSpecifier || isDynamic) && LAYOUT_SPECIFIER.test(node.text)) {
        found.push(`import ${node.text}`);
      } else if (LAYOUT_STRINGS.test(node.text)) {
        found.push(`string ${node.text}`);
      }
    } else if (
      ts.isPropertyAccessExpression(node) &&
      node.name.text === "uiLayout" &&
      node.expression.getText(sf).endsWith("dataset")
    ) {
      found.push("dataset.uiLayout");
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

function isSource(path: string): boolean {
  return /\.tsx?$/.test(path);
}

function listFiles(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name === "node_modules") continue;
      out.push(...listFiles(full));
    } else if (isSource(full)) {
      out.push(full);
    }
  }
  return out;
}

/** Offenders among `files` (posix paths relative to `frontend/` mapped to their source). */
function offendersIn(files: ReadonlyMap<string, string>): string[] {
  const out: string[] = [];
  for (const [path, source] of files) {
    if (!path.startsWith(`${SCAN_DIR}/`) || path.startsWith(ALLOWED_PREFIX)) continue;
    const reads = findLayoutReads(source, path);
    if (reads.length > 0) out.push(`${path}: ${reads.join(", ")}`);
  }
  return out;
}

function realTree(): Map<string, string> {
  const files = new Map<string, string>();
  for (const file of listFiles(join(FRONTEND_ROOT, SCAN_DIR))) {
    files.set(relative(FRONTEND_ROOT, file).split(sep).join("/"), readFileSync(file, "utf8"));
  }
  return files;
}

describe("no layout branching in features", () => {
  it("scans real files (guards against an empty walk)", () => {
    const tree = realTree();
    expect(tree.size).toBeGreaterThan(50);
    expect([...tree.keys()].some((p) => p.startsWith(ALLOWED_PREFIX))).toBe(true);
  });

  it("no file under src/features outside overview/homes reads the layout", () => {
    expect(offendersIn(realTree())).toEqual([]);
  });

  it("the homes folder does read it (the allowlist is not vacuous)", () => {
    const tree = realTree();
    const homes = [...tree].filter(([p]) => p.startsWith(ALLOWED_PREFIX));
    expect(homes.some(([p, src]) => findLayoutReads(src, p).length > 0)).toBe(true);
  });

  it("fails on a planted fixture under features, and passes it under overview/homes", () => {
    const planted = [
      'import { useUiLayout } from "../../design-system";',
      "export function Page() {",
      "  const layout = useUiLayout();",
      '  return layout.id === "console" ? <p>dense</p> : <p>roomy</p>;',
      "}",
    ].join("\n");
    const tree = new Map(realTree());
    tree.set("src/features/catalog/PlantedPage.tsx", planted);
    expect(offendersIn(tree)).toEqual([
      "src/features/catalog/PlantedPage.tsx: name useUiLayout, name useUiLayout",
    ]);
    const allowed = new Map(realTree());
    allowed.set("src/features/overview/homes/console/Planted.tsx", planted);
    expect(offendersIn(allowed)).toEqual([]);
  });

  it("scanner finds every way of reading the layout and ignores prose", () => {
    const src = [
      'import { getLayoutModule } from "../../app/layouts/registry";',
      'import type { UiLayout } from "../../design-system/layouts";',
      'const lazyOne = () => import("../../app/layouts/console");',
      "const id = useThemeStore((s) => s.layoutId);",
      'const el = document.querySelector("[data-ui-layout]");',
      "const v = root.dataset.uiLayout;",
    ].join("\n");
    expect(findLayoutReads(src, "fixture.ts")).toEqual([
      "name getLayoutModule",
      "import ../../app/layouts/registry",
      "import ../../design-system/layouts",
      "import ../../app/layouts/console",
      "name layoutId",
      "string [data-ui-layout]",
      "dataset.uiLayout",
      "name uiLayout",
    ]);
    const prose = [
      "// the layout of this card is a grid",
      'const label = "Layout";',
      "const pageLayout = 1;",
    ].join("\n");
    expect(findLayoutReads(prose, "fixture.ts")).toEqual([]);
  });
});
