# App layouts (PRP-142)

`Shell.tsx` computes one `ShellModel` with `useShellModel()` and renders the active layout's `Shell` (`registry.ts`). The index route renders the active layout's `Home` through `features/overview/homes/HomeSwitch.tsx`. The layout data (style, mode, density, navigation, typography) lives in `src/design-system/layouts/`.

| Path                            | Owner                                  | Holds                                                                                                                                                         |
| ------------------------------- | -------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `contract.ts`                   | item 1 (frozen, additive changes only) | `ShellModel`, `LayoutShellProps`, `LayoutModule { Shell, Home, ready }`                                                                                       |
| `registry.ts`                   | item 1, then item 12                   | id to module; the Map module behind a dynamic import; `selectableLayoutIds()`, `getLayoutModule()`                                                            |
| `shared/`                       | item 1                                 | `useShellModel`, `AllPagesNav` (the PRP-140 list), `SkipLink`, `HeaderControls`, `HeaderLogo`, `LiveIndicator`, `PagePalette`, `navIcons`, `PlaceholderShell` |
| `classic/`                      | item 1; deleted by item 12             | today's shell, unchanged                                                                                                                                      |
| `console/`, `briefing/`, `map/` | items 4, 5, 6                          | placeholders with `ready: false` until the layout is complete                                                                                                 |

## Contract every `Shell` meets (`layout-shell-contract.test.tsx`)

- `SkipLink` first; exactly one `<main id="main-content" tabIndex={-1}>` around `<Outlet />` inside an `ErrorBoundary`.
- Exactly one navigation landmark named "Primary". A Fluent `Nav` is a plain `div`: give it `role="navigation"` (as `PlaceholderShell` does); `NavDrawer` sets it itself. `AllPagesNav` renders inside either one, which provides the selected value (`model.selectedTo ?? ""`, always set on the first render).
- `SandboxBanner`, `HeaderControls` (domain switcher and account menu) and the one `CopilotDock`.
- Present `model.items` / `model.sections` only. Never filter entries again or add your own: visibility is `isNavItemVisible` in `useShellModel`.
- No Tabster `Mover` or `NavDrawerBody` on navigation; arrow keys through `useNavArrowKeys`.

## Ready flags

A module with `ready: false` is not selectable: it is absent from the account menu, a stored or default choice of it resolves to `classic`, and `getLayoutModule` falls back to `classic`. The Map readiness lives in `map/ready.ts` so the registry can know it without loading the module. Set `ready: true` only when the layout is complete.

## Tests with a fake ready layout

Mock the layout's `index.ts` by path (`vi.mock("./layouts/console", ...)`) and call `useThemeStore.getState().setSelectableLayouts(selectableLayoutIds())`; see `layout-switch.test.tsx`. `layout-test-harness.tsx` renders the routes inside the full provider stack, `AppThemeProvider` included.
