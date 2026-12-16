# Layouts (PRP-142)

A layout is typed presentation data: which UI style it inherits, its preferred colour mode, density, how the one navigation model is drawn, and its type stacks. The shell and the home of each layout live in `src/app/layouts/<id>/` and `src/features/overview/homes/<id>/`; this directory holds only the data, the resolver and the context.

| id         | Label    | Inherits style       | Preferred mode | Density     | Navigation               |
| ---------- | -------- | -------------------- | -------------- | ----------- | ------------------------ |
| `classic`  | Classic  | the user's own style | the style's    | comfortable | `drawer` (today's shell) |
| `console`  | Console  | `ops-console`        | dark           | compact     | `rail`                   |
| `briefing` | Briefing | `enterprise-fluent`  | light          | comfortable | `topbar`                 |
| `map`      | Map      | `enterprise-fluent`  | dark           | compact     | `tasks`                  |

`classic` is today's shell and stays the built-in default (`DEFAULT_LAYOUT_ID`) until item 12, which makes `briefing` the default and removes `classic`. Map uses the active theme pack's brand ramp; there is no layout colour.

## Rule: layout is presentation, never permission enforcement (NS-10)

Nothing in this directory may import from `src/api`, `src/auth`, role hooks, authorization helpers, `src/app` or a feature. `no-api-import.test.ts` enforces it. A layout never adds or removes a request, a route or a permission outcome (`src/app/theme-requests.test.tsx`).

Pages never read the layout: no file under `src/features/` outside `src/features/overview/homes/` may call `useUiLayout()` or name a layout id (`tests/static/no-layout-branching.test.ts`). Pages get density and typography from the design-system primitives.

## Typography

System font stacks only (no web fonts, clarification 12). `typography` is `{ bodyFamily, displayFamily, monoFamily, displayWeight }`; Briefing's `displayFamily` is a serif stack. Item 2 reads it; it is data here.

## Selectable layouts

A layout is selectable only when its module in `src/app/layouts/registry.ts` says `ready: true`. `Providers.tsx` registers the selectable ids with `useThemeStore().setSelectableLayouts(...)` before the first paint; until then only `classic` is selectable. The account menu's "Layout" group lists the selectable layouts and is absent while `classic` is the only one.

## Precedence (see `../theme-store.ts` and `resolve.ts`)

The store keeps `layoutId` as an optional field of the existing `ns.theme` record, with the same guarded read and write as `styleId`.

Effective layout, each step only when that layout is selectable:

1. The stored `layoutId`. A stored id that is known but not selectable is skipped, and step 2 is skipped too (the user did choose a layout).
2. With no `layoutId` stored: the `styleId` that was stored when the record was read maps once, `ops-console` to `console`, `enterprise-fluent` to `briefing`. The mapping is computed in memory and never written; a style picked later in the session does not switch the layout.
3. The deployment default, `defaultLayout` in `config.json`.
4. `DEFAULT_LAYOUT_ID`.

An unknown stored `layoutId` is ignored on read (and dropped on the next write). A stored record without `layoutId` is not rewritten until the user chooses a layout, a mode, a pack or a style.

Effective style: the layout's `styleId`, except under `classic`, where it is today's rule (user choice, then deployment `defaultUiStyle`, then `enterprise-fluent`).

Effective mode: the user's choice, then the deployment default, then the layout's `preferredMode` (under `classic`, the style's `preferredMode`).

Consequence while no layout but `classic` is ready (items 1 to 11): every input resolves to `classic`, so the style and mode follow exactly the pre-PRP-142 rules and nothing changes for any user. `theme.test.tsx` and `layouts.test.ts` pin this.

`AppThemeProvider` resolves the style from the layout (`layoutStyleId`), sets `data-ui-layout` on the provider root next to `data-ui-style`, and provides `useUiLayout()`.
