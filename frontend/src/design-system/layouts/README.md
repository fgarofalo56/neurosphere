# Layouts (PRP-142)

A layout is typed presentation data: which UI style it inherits, its preferred colour mode, density, how the one navigation model is drawn, and its type stacks. The shell and the home of each layout live in `src/app/layouts/<id>/` and `src/features/overview/homes/<id>/`; this directory holds only the data, the resolver and the context.

| id         | Label    | Inherits style      | Preferred mode | Density     | Navigation |
| ---------- | -------- | ------------------- | -------------- | ----------- | ---------- |
| `console`  | Console  | `ops-console`       | dark           | compact     | `rail`     |
| `briefing` | Briefing | `enterprise-fluent` | light          | comfortable | `topbar`   |
| `map`      | Map      | `enterprise-fluent` | dark           | compact     | `tasks`    |

`briefing` is the built-in default (`DEFAULT_LAYOUT_ID`, clarification 3). The interim `classic` layout was removed by item 12: a stored `classic` is ignored and falls back to the default. Map uses the active theme pack's brand ramp; there is no layout colour.

## Rule: layout is presentation, never permission enforcement (NS-10)

Nothing in this directory may import from `src/api`, `src/auth`, role hooks, authorization helpers, `src/app` or a feature. `no-api-import.test.ts` enforces it. A layout never adds or removes a request, a route or a permission outcome (`src/app/theme-requests.test.tsx`).

Pages never read the layout: no file under `src/features/` outside `src/features/overview/homes/` may call `useUiLayout()` or name a layout id (`tests/static/no-layout-branching.test.ts`). Pages get density and typography from the design-system primitives.

## Typography

System font stacks only (no web fonts, clarification 12). `typography` is `{ bodyFamily, displayFamily, monoFamily, displayWeight }`; Briefing's `displayFamily` is a serif stack.

## Selectable layouts

A layout is selectable only when its module in `src/app/layouts/registry.ts` says `ready: true`. The store is created with every layout selectable, so the first render already shows the resolved layout (never a shell the registry would not offer); `Providers.tsx` then registers the ready ids with `useThemeStore().setSelectableLayouts(...)`. The account menu's "Layout" group lists the selectable layouts.

## Precedence (see `../theme-store.ts` and `resolve.ts`)

The store keeps `layoutId` as an optional field of the existing `ns.theme` record, with the same guarded read and write as `styleId`.

Effective layout, each step only when that layout is selectable:

1. The stored `layoutId`. A stored id that is known but not selectable is skipped, and step 2 is skipped too (the user did choose a layout). A stored `classic` (interim build) is unknown: it is ignored and its `styleId` does not map either.
2. With no `layoutId` stored: the `styleId` that was stored when the record was read maps once, `ops-console` to `console`, `enterprise-fluent` to `briefing`. The mapping is computed in memory and never written.
3. The deployment default, `defaultLayout` in `config.json` (an old `defaultUiStyle` maps the same way when no `defaultLayout` is set).
4. `DEFAULT_LAYOUT_ID`.

An unknown stored `layoutId` is ignored on read (and dropped on the next write). A stored record without `layoutId` is not rewritten until the user chooses a layout, a mode or a pack.

Effective style: always the style the effective layout inherits. The "UI style" menu group no longer exists; `UiStyleId` stays the internal token layer.

Effective mode: the user's choice, then the deployment default, then the layout's `preferredMode`.

`AppThemeProvider` resolves the style from the layout, sets `data-ui-layout` on the provider root next to `data-ui-style`, and provides `useUiLayout()`.
