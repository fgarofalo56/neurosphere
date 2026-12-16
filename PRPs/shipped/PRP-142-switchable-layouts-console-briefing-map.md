---
name: PRP-142-switchable-layouts-console-briefing-map
status: shipped
shipped: 2026-12-16
pr: 550
ac_not_met: [AC7, AC13, AC14, AC15, AC16]
started: 2026-12-16
execution: session
max_lanes: 4
priority: P0
order: 1
review: required
created: 2026-12-15
model: sonnet
orchestrator_model: sonnet
implementer_model: sonnet
phase: 9
ns: NS-08, NS-10
depends_on: []
wave: W24b
branch: prp-142-switchable-layouts
allow_parallel: true
issues: [540]
---

# PRP-142: Three switchable layouts (Console, Briefing, Map) and the usability pass on every page

## Goal
Give every signed-in user a choice of three layouts, set from the account menu, remembered per user and switched without a reload: **Console** (dark-first, dense, icon rail plus the page list of the current area, Ctrl K palette, KPI strip with sparklines, a "Needs attention" list), **Briefing** (light-first, typographic, the home page is a written briefing with decisions that each have one button, five top navigation items plus an "All pages" sheet, policies read as sentences) and **Map** (the estate map is the home page, a task rail, an inspector, the assistant in a persistent side panel, sources drawn as feeds into the estate). The three are the directions A, B and C the owner reviewed on 2026-12-15 and answered with "i like them all, can these just be options that a user can set?".

A layout is a shell (navigation chrome, header, density), a home screen and presentation variants of a small set of shared primitives. There is one set of pages, routes, data hooks and permission gates. In the same pass every page family is moved onto the shared primitives so the defects the owner called unacceptable disappear in all three layouts: raw canonical ids as primary labels, paragraphs of disclaimers at the top of pages, KPI tiles that say "unknown", admin pages that are tables of internal component names, a 15-link text row as admin sub-navigation, jargon empty states, "status unavailable" while loading, and pages listed in the navigation that answer 403 or 503.

This PRP is part of the usability pass tracked in issue #540. The feature backlog is frozen until the hosted product is usable (owner decision, 2026-12-15), so this PRP is ordered ahead of every backlog PRP (`priority: P0`, `order: 1`). It is done when it works on the hosted site as the owner's account, checked in a browser, not when the file moves to `shipped/`.

Out of scope: any new API route, permission, contract or store; any new page or route path (each layout's home is the existing index route `/`); a server-side store for the layout choice (a separate follow-up, see "Follow-up"); backend fixes from #540 (worker grants, readiness, the 409 on `/finops/forecast`); an "All domains" estate view (the product is scoped to one selected domain, `frontend/src/app/domain.tsx`); new theme packs or a new brand colour; web fonts; a new npm dependency.

## Why
- Owner decisions of 2026-12-15, binding here. They are recorded in issue #540 ("Redesign: three clickable directions for the owner to choose from, then rebuild the shell and pages to the chosen one") and in this PRP's clarifications; `docs/DECISIONS-LOG.md` gets its row (D21) in the close-out commit of this PRP, not before. (1) All three directions ship as a per-user setting. (2) The backlog is frozen until hosted is usable. (3) Done means checked on hosted as the owner. (4) The eight defects listed in the Goal are fixed in every layout.
- The mockups the owner reviewed are not in git. They are in the main checkout only: `temp/ui-directions/index.html`, `a.html`, `b.html`, `c.html`, `src/` (`shared.js` sample estate, one source per direction) and `shots/` (ten screenshots per direction: home, map, catalog, governance, sources in light and dark, and the first-run state). Item 1 copies them to `docs/design/prp-142/` so every worktree has them.
- Today a presentation choice already exists, but it is only colour and density. PRP-30 shipped two UI styles, `ops-console` and `enterprise-fluent` (`frontend/src/design-system/styles/registry.ts:4-6`), chosen from the account menu (`frontend/src/app/UserMenu.tsx:75-83`), stored with the theme mode and pack under one key, `ns.theme` (`frontend/src/design-system/theme-store.ts:9,49-72`), with a deployment default from `config.json` (`frontend/src/app/Providers.tsx:20-31`, `frontend/src/app/config.ts`). Both styles share one shell: one header, one grouped side navigation (`frontend/src/app/Shell.tsx:441-520`), one home page (`frontend/src/features/overview/OverviewPage.tsx`).
- The defects, in the code:
  - The domain picker shows the id: `domainLabel` returns `<domain_id> (name unavailable)` when the catalog has no name (`frontend/src/app/domain.tsx:46,56-61`), and `DomainSwitcher` falls back to the bare id (`frontend/src/app/DomainSwitcher.tsx:17-20`).
  - KPI tiles print the word: `STRINGS.unknown` is `"unknown"` and is passed as a KPI value (`frontend/src/features/overview/OverviewPage.tsx:169,302`, `frontend/src/features/overview/strings.ts:10`); the `KpiCard` contract asks for it (`frontend/src/design-system/components/KpiCard.tsx:60`).
  - The Connectors page prints "status unavailable" (`frontend/src/features/admin/sources/strings.ts:107,110`).
  - Admin sub-navigation is a wrapping row of text links, one per admin area plus "Console" (`frontend/src/features/admin/shared/AdminTabs.tsx:18-33`; `areas.ts` lists the areas).
  - `PageHeader.description` is free `ReactNode` with no length rule (`frontend/src/design-system/page/PageHeader.tsx:33-42`), which is how paragraphs got there.
  - `EmptyState` has an optional `action` (`frontend/src/design-system/components/states.tsx:38-57`); nothing requires a next step.
- Navigation that answers 403: fixed by PR #541 (`fix/540-owner-access`, open on 2026-12-15), which gates entries on what the server derived (`frontend/src/app/derivedAccess.ts`, `GET /api/v1/me/access`, merged with the permissions of `GET /api/v1/me/domains`). This PRP starts only after #541 is merged and keeps that gate as the single source of navigation visibility in all three layouts.

## Acceptance criteria
Every criterion below is checked in a browser (Playwright on the mock API in CI, then by hand or headed on hosted). "Each layout" means Console, Briefing and Map.

- [x] Given the account menu, When it opens, Then it has a "Layout" radio group with Console, Briefing and Map (no "UI style" group), the theme mode group (Light, Dark, High contrast) and the theme pack group; choosing a layout changes the shell at once with no page load (`performance.getEntriesByType("navigation")` still has one entry), keeps the route, the query string and the selected domain, moves focus to the main landmark, and sends no request that the new chrome does not need.
- [x] Given a chosen layout, When the browser reloads or the user signs in again in the same browser profile, Then the same layout is shown; the choice is stored under the existing `ns.theme` key as `layoutId`; a stored value that is not a known layout is ignored; a stored record without `layoutId` is not rewritten until the user chooses.
- [x] Given a first visit with nothing stored, Then the deployment default (`defaultLayout` in `config.json`) applies, else the built-in default (clarification 3); a stored `styleId` from before this PRP maps once to a layout (`ops-console` to Console, `enterprise-fluent` to Briefing) only when no `layoutId` is stored.
- [x] Given any route of `frontend/src/app/route-manifest.json` (71 today), When it is opened in each layout, Then the same page component renders, the same API requests are made (the request-parity test of `frontend/src/app/theme-requests.test.tsx`, extended over layouts) and the same permission outcome applies. No file under `frontend/src/features/` outside `features/overview/homes/` reads the layout id (static test).
- [x] Given a user without a permission, When the navigation of each layout renders (rail, top bar, "All pages" sheet, task rail, palette results), Then every entry hidden by `isNavItemVisible` in one layout is hidden in all of them, and a deep link to a hidden page still gets the API's 403 shown as the designed "No access" state.
- [x] Console: an icon rail with one icon per navigation group that has a visible entry, each with an accessible name and a tooltip; the page list shows only the pages of the current area; Ctrl K (and the search field) opens a palette that finds any visible page by name and opens it with Enter; the home page shows a KPI strip with sparklines, the "Needs attention" list where each item has exactly one action, sources and recent activity.
- [ ] Briefing: five top navigation items (Briefing, Estate map, Agents and policies, Sources, All pages); "All pages" opens a sheet with every visible page in its group; the home page opens with one written sentence built from counts by fixed templates (no model call), then "Needs a decision" where each item has exactly one button, then spending in a sentence with a chart; the policies page shows each policy as a sentence with its compliance figure.
- [x] Map: the home page is the estate map of the selected domain with agents clustered around the models, tools and data they use; a task rail lists tasks, not pages, and links to "Browse all pages"; choosing a node opens the inspector; the assistant sits in a side panel (the existing copilot, with its "not configured" state when it is off); the Sources page draws each source as a feed into the estate, a failing source as a broken line with its fix action. Every task that can be done on the canvas can be done without it: the home page has a "Table view" link to `/map/table`, the inspector content is reachable from the table, and the feed drawing has an equivalent list.
- [x] Names: on every page in each layout no visible text outside an element marked `data-slot="entity-id"` matches a canonical id (`<cloud>:<customer>:<deployment>:...`); the id is shown second, in monospace, with a copy control; the domain picker shows names, and for a domain without a catalog name a readable name derived from the last id segment, never the text "name unavailable".
- [x] Page tops: between the `h1` and the first content region no page has more than one sentence (at most 160 characters); caveats that must stay are in a help popover opened by a labelled button. KPI tiles never show the word "unknown": a tile shows a value, a skeleton while loading, "No data yet" with a link to the next step, or "Could not load" with Retry. No status text says "unavailable" while its request is still pending (a skeleton is shown).
- [x] Empty states: every empty state names the next action and links to it (a test per page family asserts the link target); hosted real-tenant mode with zero or one connected source shows the first-run state from the mockups on each home and on the Sources page (numbered steps, "0 of 4 sources connected"), not empty charts.
- [x] Admin: no admin page lists internal component names as its primary content (names are product words, the technical name is secondary text); the 15-link text row is gone, replaced by the layout's own secondary navigation for the Admin area (the page list in Console, a grouped list in the "All pages" sheet in Briefing and Map, and a local section list on the admin landing page); the Connectors page keeps the "Grant worker access" action and its states from PR #542, shown as a row-level fix with the reason in words.
- [ ] Accessibility in each layout: axe reports 0 serious or critical violations in light, dark and high contrast; every control is reachable and operable from the keyboard with a visible focus ring; one `main`, one "Primary" navigation landmark, one `h1`; the skip link works; targets are at least 24 by 24 px; with `prefers-reduced-motion: reduce` nothing animates (map transitions, sheet, palette, feed lines).
- [ ] Performance: in Console and Briefing the map renderer (`sigma`, `graphology`, `frontend/src/features/map/renderer.ts`) is not requested until a map page is opened (checked on the production build: the entry chunk does not contain it, and a network assertion sees no map chunk on `/`, `/catalog` and `/admin/sources/connectors`). In Map the renderer chunk loads after the first paint of the shell.
- [ ] Map scale: with the mock estate grown to 500 and to 2000 nodes the Map home stays usable under the stated rule (see "Scaling rule"): clusters collapse to one node with a member count above the budget, labels and halos drop out by level of detail, and the truncation notice appears at the server budget.
- [ ] Hosted (definition of done): after the operator deploys a build that contains this PRP, the owner's account opens the hosted site and, in each layout, the home page, the map, the catalog, policies and violations, the Connectors page and every page of the navigation either works with data or shows a designed state with a next step; the walk is recorded under `docs/evidence/PRP-142/`. Until that walk is recorded the completion note says OPEN and issue #540 stays open.
- PRP exit: touched frontend suites, lint, typecheck and the a11y and visual projects pass; the visual baseline count equals the matrix below; `validate_planning.py` passes; PR open with CI green.

## Clarifications (decided)
| # | Question | Options offered | Decision |
|---|---|---|---|
| 1 | How do the three layouts relate to the two PRP-30 UI styles | (a) layouts replace the styles as the user's choice, each layout inherits one style; (b) layout and style are two independent settings | **(a).** A layout names the style it inherits: Console inherits `ops-console`, Briefing inherits `enterprise-fluent`, Map inherits `enterprise-fluent` surfaces with compact rails. The "UI style" menu group is removed; `UiStyleId` and `useUiStyle()` stay as the internal token layer so the PRP-30 primitives keep working. Theme mode (light, dark, high contrast) and theme pack stay independent of the layout. Reason: (b) is 3 layouts x 2 styles x 3 modes, six looks to design and test for no user need, and the owner asked for three options, not six |
| 2 | Names | Operations console, Executive governance, Graph-native; Console, Briefing, Map | Console, Briefing, Map (ids `console`, `briefing`, `map`). Confirmed by the owner 2026-12-16; the labels are one constant each |
| 3 | Built-in default layout | Console; Briefing; Map | Briefing (confirmed by the owner 2026-12-16). It has the least jargon, the clearest first-run state and is light-first like today's default style. A deployment can set `defaultLayout`. |
| 4 | Where the choice is stored | the existing `ns.theme` record; a new key; the server | The existing `ns.theme` record, new field `layoutId`, same guarded read and write as `styleId` (`theme-store.ts:49-72`). Client-side only in this PRP |
| 5 | What happens to today's shell while the layouts are built | switch at once; keep it as the default until the layouts are complete | Keep it as `classic`, the default, until item 12. The Layout menu group lists a layout only when its module says `ready: true`, so nothing changes for a user until a layout is complete. Item 12 makes the clarification 3 layout the default and removes `classic`, the classic home and their baselines in one revertable commit |
| 6 | Who owns the grouped navigation of PRP-140 | rewrite per layout; one model, three presentations | One model (`groupNavItems`, `isNavItemVisible`, nine groups). The collapsible list of PRP-140 moves unchanged into a shared `AllPagesNav` and is the page list of Console, the "All pages" sheet of Briefing and "Browse all pages" in Map. Its tests keep their assertions |
| 7 | Decision and attention buttons | new one-click writes; links to the existing pages and actions | Links. Each item's one button opens the existing page or dialog that does the work (review queue, undeclared agents, cost dashboard, exception request). "Grant access" opens the Connectors page on that row, where the PR #542 action runs with its own confirmation and permission check. No new write path, so the action executor and authorization rules are untouched |
| 8 | Briefing sentences and policy sentences | a model writes them; fixed templates | Fixed templates over counts and rule fields, with a fallback to the policy name and description for a rule kind without a template. No model call |
| 9 | Map when a normal page is open | keep the canvas alive behind every page; map is the home and pages take the centre pane | The map is the home. A page route renders in the centre pane with the task rail and the assistant panel in place, as in the C mockup's Sources and Catalog screens; the canvas is not kept running behind an opaque page. Viewport, selection and filters are kept (URL and the query cache) so "Estate at a glance" returns to the same view |
| 10 | Map accent colour (the mockup uses a violet) | add a brand colour; use the active theme pack | Use the active theme pack's brand ramp. Brand colour belongs to theme packs (PRP-24); a violet pack can be added later without touching a layout |
| 11 | Pages a deployment has switched off (503) | hide by probing each page; hide from one existing availability read; show a designed state | Hide an entry only when one existing read that any signed-in user may make reports the component off. Item 1 checks `GET /api/v1/capabilities`, `/api/v1/sandbox/status`, `/api/v1/copilot/status` and `/api/v1/governance/policy/status` (UNVERIFIED which components they cover). Where no such read exists the entry stays and the page shows "Not enabled" with a link to the admin page that enables it; a follow-up issue asks for one availability read. No per-entry probe requests |
| 12 | Icons and fonts | add an icon package and web fonts; inline SVG and system font stacks | Inline SVG icons in the design system and system font stacks (a serif stack for Briefing display headings). No dependency, lockfile or licence change |
| 13 | How frontend tests run in item worktrees | junction to the main checkout's `node_modules`; a real install per worktree; CI only | A real `pnpm install --frozen-lockfile` in each item worktree, made by the orchestrator before dispatch (see Gotchas). Reason: these are UI items and need a seconds-long vitest, tsc and eslint loop; CI-only is a 40-minute loop per attempt, and a junction makes pnpm relink the main checkout |

### Visual baseline matrix (decided)
Today: 94 images = 2 styles x (23 pages x light and dark + 1 high-contrast home) (`frontend/tests/e2e/visual/visual.spec.ts:26-57,87-98`). A full matrix for three layouts would be 3 x 2 x 26 + 3 = 159. The matrix after this PRP is bounded to **105**:

| Set | Pages | Layouts x modes | Images |
|---|---|---|---|
| Full page set: the 23 pages of today plus `/catalog`, `/governance/policies`, `/governance/violations` | 26 | each layout in its preferred mode (Console dark, Briefing light, Map dark) | 78 |
| Smoke set: home, map, catalog, violations, connectors | 5 | each layout in the other of light and dark | 15 |
| High contrast | home | each layout | 3 |
| First run (no source connected) | home, connectors | each layout, preferred mode | 6 |
| Narrow (480 px wide) | home | each layout, preferred mode | 3 |

The spec computes the list from these sets and a test fails if the number of image files differs from the computed count or exceeds 110. The 94 classic images stay untouched until item 12, which deletes them and writes the 105 in the pinned Playwright image. Theme pack stays `default` only, as today.

Accessibility matrix: `themes.a11y.spec.ts` runs layouts x modes x packs (3 x 3 x 2 = 18 combinations, 12 today); `routes.a11y.spec.ts` runs every route in the default layout and a ten-route sample in the other two.

### Scaling rule for the Map layout (decided)
Reuse what `features/map` does; add no second renderer and no client-side layout engine.
- The server budget stays the limit: the client never asks for or holds more than `NODE_BUDGET` nodes (2000, `frontend/src/features/map/hooks.ts:38-43`, `types.ts:42`), and shows the existing truncation notice at the budget (`strings.ts:37-42`).
- Level of detail by node count on screen: up to 150 nodes, everything (halos on, `HALO_MAX_NODES`, `mapGraph.ts:94`); 151 to 400, halos off and labels only for clusters, selected, hovered and searched nodes; above 400, each domain cluster renders as one cluster node with its member count (the existing `cluster` kind and `cluster_id` membership, `mapGraph.ts:31-34,313-320`) and expands on click or Enter through the existing viewport request with `cluster_id`.
- The non-graph equivalent has no such limit: `/map/table` pages through the same data.
- Headless frame rates are SwiftShader software rendering and are never reported as a performance result; a frame-rate claim needs a headed run at the console (not over Remote Desktop, which pins about 32 fps).

## Context manifest

### Files to read first
- The mockups: `docs/design/prp-142/` after item 1 (until then `temp/ui-directions/` in the main checkout): `index.html` (what each direction optimizes for), `shots/a-home-dark.png`, `b-home-light.png`, `c-home-dark.png`, `b-firstrun.png`, `c-sources-light.png`, then the direction's own `src/<a|b|c>.html`.
- `frontend/src/app/Shell.tsx:46-52,210-226,229-397,441-520` - constants, `useCompact`, `ShellNavLink`, `ShellNav`, `useNavArrowKeys`, `Shell` (skip link, header, drawer, `main`, the one `CopilotDock`).
- `frontend/src/app/navigation.ts`, `frontend/src/app/workspaceNav.ts`, `frontend/src/app/navGroupStore.ts` - the navigation model, the nine groups, visibility, the stored group choices.
- `frontend/src/app/derivedAccess.ts` (from PR #541) and `frontend/src/app/domain.tsx` - server-derived roles and permissions, the domain list and `domainLabel`.
- `frontend/src/design-system/theme-store.ts`, `styles/{types,registry,context,resolve}.ts`, `AppThemeProvider.tsx`, `index.ts` - how a style is stored, resolved and provided; the pattern the layout layer copies.
- `frontend/src/app/UserMenu.tsx`, `frontend/src/app/Providers.tsx:20-31`, `frontend/src/app/config.ts` - the menu and the deployment default.
- `frontend/src/design-system/components/{KpiCard,DataTable,states,status}.tsx`, `page/{PageHeader,PageTemplate}.tsx` - the primitives that get variants.
- `frontend/src/app/routes.tsx`, `appRoutes.ts`, `route-manifest.json`, `route-manifest.test.ts`, `frontend/src/features/overview/routes.tsx` - the route tree and the home route.
- `frontend/src/features/map/{routes.tsx,index.ts,MapPage.tsx,MapCanvas.tsx,renderer.ts,mapGraph.ts,hooks.ts,motion.ts}` and `frontend/src/features/map-table/` - the renderer, the budget, reduced motion and the table equivalent.
- `frontend/src/features/admin/shared/{AdminTabs,AdminConsoleHome,areas,AdminStates}.tsx`, `frontend/src/features/admin/sources/{ConnectorsPage.tsx,strings.ts}`, `frontend/src/features/source-status/NoDataEmptyState.tsx`.
- Tests: `frontend/src/app/{shell,nav-groups,nav-keys,sandbox-shell,providers-theme,theme-requests}.test.tsx`, `navGroups.test.ts`, `frontend/tests/static/no-native-controls.test.ts`, `frontend/tests/e2e/shell.spec.ts`, `frontend/tests/e2e/a11y/{axe-aggregate,axe-support,route-samples}.ts`, `aria-tree.a11y.spec.ts`, `keyboard-flows.a11y.spec.ts`, `themes.a11y.spec.ts`, `frontend/tests/e2e/visual/{visual,layout}.spec.ts`, `frontend/scripts/update-visual-baselines.mjs`, `frontend/tests/hosted/{hosted-nav-walk.spec.ts,nav-walk-support.ts}`.
- `PRPs/reference/parallel-build-reference.md` (tiers, commands, traps) and `PRPs/shipped/PRP-30-visual-redesign-and-switchable-ui-styles.md` (the style contract and how a presentation layer was added without touching data).

### Interfaces consumed
- Shipped: `NavItem`, `isNavItemVisible`, `groupNavItems`, `selectedNavTo`, `groupOfPath`, `isGroupOpen`, `useNavGroupStore`, `useAppNavItems`, `useSelectedDomain`, `useDomainData`, `useUiStyle`, `useThemeStore`, `PageTemplate`, `KpiCard`, `DataTable`, `EmptyState`, `LoadingState`, `ErrorState`, `StatusPill`, `HealthIndicator`, `Sparkline`, `TimeSeriesChart`, `CopilotDock`, the map viewport and neighbourhood hooks, `NoDataEmptyState` and `GET /api/v1/sources/status` (PRP-139).
- From PR #541 (must be merged first): `useDerivedAccess`, the `permission` field set on every navigation entry, `useVisibleAreas`.
- From PR #542 (merged, `a7c19643`): the "Grant worker access" action and strings on the Connectors page (`sources/strings.ts:215-222`).
- Not changed: every API route, every data hook's request, `NsRole`, permissions, the contracts package.

### Interfaces provided (frozen by item 1; later changes are additive only)
- `design-system/layouts`: `LayoutId = "classic" | "console" | "briefing" | "map"` (`classic` leaves the union in item 12); `UiLayout { id, displayName, styleId, preferredMode, density, navigation: "rail" | "topbar" | "tasks" | "drawer", typography }`; `UI_LAYOUTS`, `UI_LAYOUT_IDS`, `DEFAULT_LAYOUT_ID`, `isLayoutId`, `getUiLayout`; `useUiLayout()`; the provider root carries `data-ui-layout`. Presentation data only: a test forbids an import from `api/` or `auth/`, as `styles/no-api-import.test.ts` does.
- Store: `layoutId`, `setLayout(id)`, `applyDeploymentDefault({ ..., layoutId? })`; the effective style is the layout's `styleId` unless the layout is `classic`.
- `app/layouts/contract.ts`: `ShellModel` (visible items, sections, selected entry and group, derived access, domain, compact flag) from one hook `useShellModel()`; `LayoutModule { Shell: ComponentType<{ model: ShellModel }>; Home: ComponentType; ready: boolean }`; `app/layouts/registry.ts` maps each id to its module. `Shell.tsx` computes the model once and renders the active module's `Shell`, which must render the shared `SkipLink`, exactly one `<main id="main-content">` around `<Outlet />`, one "Primary" navigation landmark, `SandboxBanner`, `DomainSwitcher` and `UserMenu`.
- Shared chrome in `app/layouts/shared/`: `AllPagesNav` (the PRP-140 list), `SkipLink`, `HeaderControls`, `PagePalette` (pages by name over the visible items), `navIcons`.
- Primitives (item 2), all in `design-system`: `PageHeader` with `summary: string` (one sentence) and `help?: ReactNode` (rendered in a popover); `KpiTile` states `value | loading | no-data | error`; `DataTable` density from the layout; `EmptyState` with a required `next: { label, to }` or `nextText`; `StatusPill` with a `pending` state; `EntityName({ name, id, kind? })`; `HelpPopover`; `humanizeId(id)`.
- `features/map`: a lazily loaded route and `EstateMap`, a lazily loaded canvas component for the Map home (item 3).
- `features/overview/homes/`: `HomeSwitch` on the index route renders the active module's `Home`; attention and decision items come from one hook `useAttentionItems()` that composes existing reads.

### Patterns to match
- Presentation layer as data plus a context: `frontend/src/design-system/styles/` (registry, resolve, context, README, the boundary test).
- Guarded persistence in one record: `theme-store.ts:49-72,106-142`.
- Placeholder modules so parallel items never edit a shared index: PRP-30 item 1 created the empty `components/`, `charts/`, `brand/` and `format/` indexes and re-exported them once from `design-system/index.ts`.
- Light imports in the shell: `workspaceNav.ts:2-3` (only `paths.ts` and `routes.tsx`, never a feature `index.ts`).
- Arrow-key movement without Tabster: `Shell.tsx:369-397`. Disclosure as a Fluent `Button` with `aria-expanded`: `Shell.tsx:316-355`.
- Per-style Playwright loops and seeded preferences: `tests/e2e/a11y/axe-support.ts` (`seedPreferences`), `tests/e2e/visual/layout.spec.ts`.
- An allowlist test over the AST: `tests/static/no-native-controls.test.ts` (the model for the "no layout branching in features" test).
- Per-test response overrides instead of shared mock state: `tests/mock-api/server.ts:2007` and the specs that use `page.route`.

### Gotchas
- **Worktrees and pnpm.** An agent worktree has no `frontend/node_modules`. Never link or junction it to the main checkout: pnpm 11 running through a junction relinks the main checkout into the worktree. The orchestrator runs `pnpm install --frozen-lockfile` at the worktree root before dispatch and checks that `frontend/node_modules` is a real directory (`python -c "import os,sys; p='frontend/node_modules'; sys.exit(1 if (os.path.islink(p) or os.path.isjunction(p)) else 0)"`). Do not set `MSYS_NO_PATHCONV` for pnpm commands (it breaks the pnpm shim). Remove the worktree's `node_modules` before the worktree is cleaned up (long paths).
- **Running tests.** `pnpm --filter @neurosphere/frontend exec vitest run <paths>`, not `pnpm test -- <paths>`. Implementers run vitest, `typecheck` and `lint` in their worktree. Playwright (e2e, a11y) runs only in the integration worktree, by the orchestrator or a verifier, one run at a time, with unique `NS_E2E_APP_PORT` and `NS_MOCK_API_PORT` (`reuseExistingServer` attaches to another worktree's server otherwise). After a Playwright version change run `playwright install` first. Background shells are reaped under memory pressure: do not run a real-stack or e2e run beside four implementers.
- **Agent worktrees branch from `main`.** Every item brief starts with merging the integration branch; the orchestrator merges `origin/main` into the integration branch before the first dispatch. A resumed agent loses its worktree: dispatch a fresh one.
- **Lane cap.** `max_lanes: 4` counts reviewers. Wave D has five items: run four, then the fifth with the reviews.
- **The shell is pinned by many tests.** Known to break and owned by a named item below: `shell.test.tsx`, `nav-groups.test.tsx`, `nav-keys.test.tsx`, `navGroups.test.ts`, `sandbox-shell.test.tsx`, `providers-theme.test.tsx`, `theme-requests.test.tsx`, `routes.test.tsx`, `route-manifest.test.ts` (it mocks `features/map/renderer` by path), `design-system/theme.test.tsx`, `styles/styles.test.ts`, `app/demo/mockups/mockups.test.tsx`, `tests/e2e/shell.spec.ts`, `aria-tree.a11y.spec.ts` (navigation and user-menu snapshots), `keyboard-flows.a11y.spec.ts`, `themes.a11y.spec.ts`, `tests/e2e/visual/**`, `tests/e2e/demo-audit.spec.ts` (style switch), and the Tab-press budgets in `tests/e2e/map-table-keyboard.spec.ts:17-23` (60) and `tests/e2e/catalog-registration/registration.spec.ts:180-186` (80): every focusable element a layout adds before `main` (rail icons, palette field, top items, task rail) raises them. Prefer focusing the skip link target over raising a budget.
- **Tabster.** Fluent dialogs, menus and drawers set `aria-hidden` on the rest of the page and inject focus sentinels. Use `hidden: true` in Testing Library queries while a dialog, the palette, the sheet or the copilot is open; do not put a Tabster `Mover` or `NavDrawerBody` on navigation (axe `aria-hidden-focus`, `Shell.tsx:127-128`); the palette and the sheet are Fluent `Dialog` or `Drawer`, the rail and top bar use the plain arrow-key handler.
- **Controls.** Native `button`, `input`, `select` and `textarea` are refused under `src/features` and `src/app` by `tests/static/no-native-controls.test.ts`; use Fluent UI v9 components. Fluent decides controlled or uncontrolled on the first render: always pass the value (`Shell.tsx:293-295`).
- **Remounts.** Switching layout swaps the shell component, so the page under `<Outlet />` remounts. TanStack `mutate` callbacks are lost on a remount: use `mutateAsync` and handle the result in the caller. Page state that must survive a switch lives in the URL or the query cache.
- **jsdom and the map.** Importing a feature `index.ts` in a unit test pulls in `sigma` and crashes jsdom; mock `features/map/renderer` as `route-manifest.test.ts:5` does, and keep the layout registry's Map module behind a dynamic import.
- **Visual baselines.** Linux only, generated by `frontend/scripts/update-visual-baselines.mjs` in the pinned Playwright image; never commit images made on Windows. Delete the old images before `visual:update`: an update keeps stale images that are inside the 1 percent tolerance (#527). The map canvas is masked in screenshots.
- **Test names.** Same-named test directories and bare-name sibling imports shadow each other in one run: give new test files unique basenames.
- **Scans.** gitleaks runs on every pushed branch and flags GUID-like and key-like literals in tests: build such values at runtime. CodeQL fails a PR on side effects inside `assert`, lambda default arguments and cyclic imports. Run Snyk code scan on new first-party code in the orchestrator (subagents do not have it).
- **Docs.** A mermaid fence in a runbook makes the runbook command test read prose as shell; `docs/design/` is not published by MkDocs and needs no nav entry.
- Shared rules and traps: `PRPs/reference/parallel-build-reference.md`.

### External references
- WAI-ARIA Authoring Practices: Disclosure pattern and Dialog (Modal) pattern, `https://www.w3.org/WAI/ARIA/apg/patterns/`; Combobox with listbox popup for the palette, `https://www.w3.org/WAI/ARIA/apg/patterns/combobox/`.
- WCAG 2.2: SC 2.5.8 Target Size (Minimum), 2.4.11 Focus Not Obscured (Minimum), 2.1.4 Character Key Shortcuts, 2.3.3 Animation from Interactions, `https://www.w3.org/TR/WCAG22/`.
- React Router route `lazy`: `https://reactrouter.com/` (route object `lazy`), used for the map route. Check the installed version's API with Context7 before writing it.

## Ownership
```ownership
owns:
  - docs/design/prp-142/**
  - docs/evidence/PRP-142/**
  - docs/accessibility/**
  - frontend/src/design-system/layouts/**
  - frontend/src/design-system/components/**
  - frontend/src/design-system/page/**
  - frontend/src/design-system/icons/**
  - frontend/src/design-system/theme-store.ts
  - frontend/src/design-system/AppThemeProvider.tsx
  - frontend/src/design-system/index.ts
  - frontend/src/design-system/theme.test.tsx
  - frontend/src/design-system/ThemeGallery.tsx
  - frontend/src/app/layouts/**
  - frontend/src/app/UserMenu.tsx
  - frontend/src/app/DomainSwitcher.tsx
  - frontend/src/app/navigation.ts
  - frontend/src/app/config.ts
  - frontend/src/app/config.test.ts
  - frontend/src/app/*.test.tsx
  - frontend/src/app/navGroups.test.ts
  - frontend/src/features/overview/**
  - frontend/src/features/map/**
  - frontend/src/features/map-table/**
  - frontend/src/features/dashboards/**
  - frontend/src/features/reconciliation/**
  - frontend/src/features/finops/**
  - frontend/src/features/federation/**
  - frontend/src/features/reports/**
  - frontend/src/features/replay/**
  - frontend/src/features/recommendations/**
  - frontend/src/features/quality/**
  - frontend/src/features/evaluations/**
  - frontend/src/features/catalog/**
  - frontend/src/features/curation/**
  - frontend/src/features/governance/**
  - frontend/src/features/interactions/**
  - frontend/src/features/audit/**
  - frontend/src/features/compliance/**
  - frontend/src/features/review/**
  - frontend/src/features/actions/**
  - frontend/src/features/gateways/**
  - frontend/src/features/admin/**
  - frontend/src/features/deploy/**
  - frontend/src/features/execution-control/**
  - frontend/src/features/mcp-admin/**
  - frontend/src/features/sandbox/**
  - frontend/src/features/workspaces/**
  - frontend/src/features/source-status/**
  - frontend/tests/static/**
  - frontend/tests/e2e/**
  - frontend/tests/hosted/**
  - changelog.d/PRP-142-switchable-layouts-console-briefing-map.md
tier1:
  - frontend/src/app/Shell.tsx
  - frontend/src/app/Providers.tsx
  - frontend/src/app/domain.tsx
tier2_appends:
  - frontend/tests/e2e/a11y/route-samples.ts
  - frontend/tests/mock-api/features/index.ts
must_not_touch:
  - frontend/src/api/**
  - frontend/src/auth/**
  - frontend/src/app/App.tsx
  - frontend/src/app/appRoutes.ts
  - frontend/src/app/route-manifest.json
  - frontend/src/app/workspaceNav.ts
  - frontend/src/design-system/themes/**
  - frontend/src/features/copilot/**
  - frontend/src/features/charts/**
  - frontend/tests/mock-api/server.ts
  - frontend/package.json
  - pnpm-lock.yaml
  - services/**
  - packages/**
  - infra/**
```
This PRP is the only one in wave W24b and the backlog is frozen, so it is the single owner of the Tier-1 shell files. Inside the PRP every shared file has one owning item and is never edited in parallel:

| Shared file | Only item | Note |
|---|---|---|
| `frontend/src/app/Shell.tsx`, `Providers.tsx`, `domain.tsx`, `DomainSwitcher.tsx`, `UserMenu.tsx`, `navigation.ts`, `config.ts` | 1 | item 12 edits `Shell.tsx`, `UserMenu.tsx` and the registry once more, after everything else merged |
| `frontend/src/design-system/index.ts`, `theme-store.ts`, `AppThemeProvider.tsx`, `layouts/**` | 1 | item 1 re-exports the item 2 names from placeholder modules, so item 2 never edits the barrel |
| `frontend/src/design-system/components/**`, `page/**`, `icons/**` | 2 | frozen when item 2 merges; a page-family item that needs a primitive change asks the orchestrator, who makes it between waves |
| `frontend/src/app/layouts/registry.ts`, `contract.ts`, `shared/**`, `classic/**` | 1 | layout items own only their own folder `app/layouts/<id>/**`, whose placeholder `index.ts` item 1 created |
| `frontend/src/features/overview/**` | 1 creates `homes/HomeSwitch.tsx`, `homes/attention.ts` and three placeholder homes; items 4, 5 and 6 each own `homes/<id>/**` only | `OverviewPage.tsx` is not edited until item 12 removes it |
| `frontend/src/features/map/**` | 3, then 6 (`estate/**` only), then 8 (page files only) | sequenced by waves B, C, D |
| `frontend/src/app/route-manifest.json`, `appRoutes.ts`, `workspaceNav.ts` | none | no route or entry is added; a change here is a plan change and stops the item |
| `frontend/tests/e2e/a11y/axe-aggregate.ts`, `axe-support.ts` | 1 (adds `LAYOUTS` and `layoutId` seeding) | every other shared e2e and a11y spec, the visual spec, the baselines and `tests/hosted/**` are item 12 only |
| `frontend/tests/e2e/visual/__screenshots__/**` | 12 | Docker, pinned image |

A page-family item owns its feature folders and the e2e spec folders of those features (for example item 11 owns `frontend/tests/e2e/admin-core/**` and `admin-sources/**`); it adds route samples only by appending lines.

## Implementation blueprint

Waves: A = item 1. B = items 2 and 3 [P]. C = items 4, 5 and 6 [P]. D = items 7, 8, 9, 10 and 11 [P] (four lanes, then the fifth). E = item 12. Merge one item at a time into the integration branch and run its touched suites after each merge. A draft PR is opened at the first merge and stays draft until item 12 is merged. After wave C the orchestrator posts screenshots of the three homes (mock API) to issue #540 for the owner; this is a preview, not a stop.

Before item 1: confirm PR #541 is merged into `origin/main` (if not, stop and say so); copy `temp/ui-directions/` from the main checkout into `docs/design/prp-142/` on the integration branch.

### Item 1 - Layout contract, store, shell seam and switcher
- Model: opus (the contract and the shell seam are frozen for eleven later items). Review: required.
- Deliverable: `design-system/layouts/` (types, registry with the four ids, resolver, context, README, boundary test); the store field and setters; `AppThemeProvider` resolving the style from the layout and setting `data-ui-layout`; `config.ts` accepting `defaultLayout` and `Providers.tsx` applying it; `app/layouts/contract.ts`, `registry.ts`, `shared/` (`useShellModel`, `AllPagesNav` moved out of `Shell.tsx` unchanged, `SkipLink`, `HeaderControls`, `PagePalette`, `navIcons` placeholders); `app/layouts/classic/` holding today's shell body unchanged; placeholder modules `app/layouts/{console,briefing,map}/index.ts` with `ready: false`; `Shell.tsx` reduced to computing the model and rendering the active module; the "Layout" group in `UserMenu.tsx` listing only ready layouts (the "UI style" group stays until item 12); `features/overview/homes/HomeSwitch.tsx`, `homes/attention.ts` (`useAttentionItems`, composing existing reads, links only) and placeholder homes; `domainLabel` and `DomainSwitcher` returning readable names (`humanizeId` for a missing name) with the id as secondary text; the availability decision of clarification 11 with its evidence; placeholder modules for the item 2 exports re-exported from `design-system/index.ts`; `tests/static/no-layout-branching.test.ts`; `LAYOUTS` and `layoutId` seeding in the a11y support files; the mockups under `docs/design/prp-142/`.
- Owned files: `docs/design/prp-142/**`, `frontend/src/design-system/layouts/**`, `theme-store.ts`, `AppThemeProvider.tsx`, `index.ts`, `theme.test.tsx`, `frontend/src/app/Shell.tsx`, `Providers.tsx`, `domain.tsx`, `DomainSwitcher.tsx`, `UserMenu.tsx`, `navigation.ts`, `config.ts`, `config.test.ts`, `frontend/src/app/layouts/{contract.ts,registry.ts,shared/**,classic/**}` and the three placeholder `index.ts`, `frontend/src/app/*.test.tsx`, `navGroups.test.ts`, `frontend/src/features/overview/homes/{HomeSwitch.tsx,attention.ts,attention.test.ts}` and placeholder homes, `frontend/src/features/overview/routes.tsx`, `frontend/tests/static/no-layout-branching.test.ts`, `frontend/tests/e2e/a11y/{axe-aggregate,axe-support}.ts`.
- Must NOT touch: `frontend/src/features/**` other than the overview files above, `design-system/components/**`, `page/**`, `themes/**`, `appRoutes.ts`, `route-manifest.json`, `workspaceNav.ts`, `tests/e2e/**` other than the two support files, `package.json`.
- Depends on: PR #541 merged.
- Acceptance criteria: with nothing stored and no ready layout the app renders exactly as before (the 94 existing baselines pass unchanged in the pinned image, and every existing unit and e2e test passes with at most import-path edits); store precedence, mapping of an old `styleId`, bad-value handling and "no write until chosen" are unit tested; the request-parity test covers `classic` plus a fake ready layout; `AllPagesNav` passes the PRP-140 tests unchanged; the domain picker shows no "name unavailable" and no bare canonical id; the no-layout-branching test passes and fails on a planted fixture.
- Tests: `design-system/layouts/layouts.test.ts`, `layouts/no-api-import.test.ts`, extended `theme.test.tsx`; new `frontend/src/app/layout-switch.test.tsx` and `layout-shell-contract.test.tsx` (each registered module renders one `main`, one "Primary" navigation, the skip link, the domain switcher and the user menu); updated `shell.test.tsx`, `nav-groups.test.tsx`, `nav-keys.test.tsx`, `sandbox-shell.test.tsx`, `providers-theme.test.tsx`, `theme-requests.test.tsx`, `routes.test.tsx`, `domain.test.tsx`, `config.test.ts`.
- Pattern references: `design-system/styles/**`, `theme-store.ts:49-142`, `Shell.tsx:259-397`, PRP-30 item 1.

### Item 2 - Shared primitives and their variants  [P]
- Model: sonnet. Review: required (every page depends on these signatures).
- Deliverable: the primitives of "Interfaces provided": `PageHeader` with `summary` and `help` (the old `description` prop kept, typed `string`, with a unit-tested 160-character rule and a console warning in development); `KpiTile` states (`KpiCard` stays as the name pages import; the word "unknown" is no longer an accepted value); `DataTable` density and header treatment from the layout; `EmptyState` with a required next step; `LoadingState` and `ErrorState` variants; `StatusPill` `pending`; `EntityName`; `HelpPopover`; `humanizeId`; inline SVG navigation icons. Typography per layout is data in `design-system/layouts` (item 1); item 2 only reads it.
- Owned files: `frontend/src/design-system/components/**`, `frontend/src/design-system/page/**`, `frontend/src/design-system/icons/**` (new), the item 1 placeholder modules it fills, `frontend/src/design-system/ThemeGallery.tsx`.
- Must NOT touch: `design-system/index.ts`, `layouts/**`, `styles/**`, `tokens/**` (ask the orchestrator for a token), `frontend/src/app/**`, `frontend/src/features/**`.
- Depends on: item 1.
- Acceptance criteria: each primitive renders in the three layouts and three modes with contrast passing the existing pair tests; `EntityName` shows the name first and the id in monospace inside `data-slot="entity-id"` with a copy control that has an accessible name; `KpiTile` never renders "unknown" and never renders 0 for missing data; `EmptyState` without a next step is a type error; existing callers compile (additive props, defaults keep today's look under `classic`).
- Tests: `components/primitives-layout.test.tsx`, `components/entity-name.test.tsx`, `components/kpi-states.test.tsx`, `page/page-header-summary.test.tsx`; existing `components.test.tsx`, `rework.test.tsx`, `additive.test.tsx`, `page.test.tsx`, `status.contrast.test.tsx` stay green.
- Pattern references: `components/KpiCard.tsx`, `states.tsx:38-57`, `page/PageTemplate.tsx:86-120`, `styles/types.ts` (`ComponentTreatment`).

### Item 3 - Map renderer split and the estate canvas  [P]
- Model: sonnet. Review: none.
- Deliverable: the `/map` route loads `MapPage` lazily (route `lazy`, with a loading state) so `sigma` and `graphology` leave the entry chunk; `features/map/index.ts` no longer re-exports `MapPage` eagerly; `features/map/estate/EstateMap.tsx`, a lazily loaded canvas wrapper for the Map home that reuses `MapCanvas`, the viewport hooks, the realtime feed and reduced motion; the level-of-detail rule of "Scaling rule" in `mapGraph.ts` and `appearance.ts`; a build check `frontend/tests/static/entry-chunk-no-map.test.ts` that reads `dist/bundle-report.json` when present.
- Owned files: `frontend/src/features/map/**`, `frontend/tests/static/entry-chunk-no-map.test.ts`, `frontend/tests/e2e/map-live/**`, `frontend/tests/e2e/map-perf.spec.ts`, `map-latency.spec.ts`, `map-reduced-motion.spec.ts`.
- Must NOT touch: `appRoutes.ts` (it keeps importing `mapRoutes`), `route-manifest.json`, `features/map-table/**`, `frontend/src/app/**`.
- Depends on: item 1.
- Acceptance criteria: on a production build the entry chunk has no `sigma`; opening `/` in `classic` requests no map chunk and opening `/map` does; `route-manifest.test.ts` passes (the lazy route keeps its path); the level-of-detail thresholds are unit tested at 150, 400 and 2000 nodes; reduced motion still stops every transition; the map e2e suites pass.
- Tests: `features/map/lod.test.ts`, `features/map/lazy-route.test.tsx`, updated `map.test.tsx`.
- Pattern references: `features/map/routes.tsx`, `mapGraph.ts:88-94,313-320,360-370`, `motion.ts:23`, `app/demo/index.tsx:29` (the one existing `lazy`).

### Item 4 - Console shell and home  [P]
- Model: sonnet. Review: required.
- Deliverable: `app/layouts/console/` (icon rail by group, page list of the current area through `AllPagesNav` filtered to one group, header with palette field, domain, time range where the page has one, theme and account controls, compact density, narrow-screen overlay) and `features/overview/homes/console/` (KPI strip with sparklines, daily spend, "Needs attention", sources, cost changes, activity; the first-run state), `ready: true`.
- Owned files: `frontend/src/app/layouts/console/**`, `frontend/src/features/overview/homes/console/**`.
- Must NOT touch: `Shell.tsx`, `registry.ts`, `shared/**`, other layouts' folders, any other feature folder.
- Depends on: items 1 and 2.
- Acceptance criteria: the Console criteria above; the palette opens with Ctrl K and from the field, lists only visible pages, closes with Escape and returns focus; rail icons have names and tooltips and are 24 px targets or larger; with no source connected the home shows the first-run steps; axe clean in three modes; keyboard walk rail, page list, main.
- Tests: `app/layouts/console/console-shell.test.tsx`, `console-palette.test.tsx`, `features/overview/homes/console/console-home.test.tsx`.
- Pattern references: `docs/design/prp-142/src/a.html`, `shots/a-home-dark.png`, `a-firstrun.png`; `Shell.tsx:369-397`.

### Item 5 - Briefing shell and home  [P]
- Model: sonnet. Review: required.
- Deliverable: `app/layouts/briefing/` (top bar with the five items, the "All pages" sheet with `AllPagesNav`, comfortable density, serif display headings from the system stack, narrow-screen menu) and `features/overview/homes/briefing/` (the briefing sentence from templates, the four figures in words, "Needs a decision", spending in a sentence with a chart; the first-run state), `ready: true`.
- Owned files: `frontend/src/app/layouts/briefing/**`, `frontend/src/features/overview/homes/briefing/**`.
- Must NOT touch: as item 4.
- Depends on: items 1 and 2.
- Acceptance criteria: the Briefing criteria above; the sheet traps focus, closes with Escape and on choosing a link, and lists exactly the entries `isNavItemVisible` allows; every template sentence has a test for zero, one and many; the first-run home matches `shots/b-firstrun.png` in structure (numbered steps, progress, one primary button).
- Tests: `app/layouts/briefing/briefing-shell.test.tsx`, `briefing-sheet.test.tsx`, `features/overview/homes/briefing/briefing-sentences.test.ts`, `briefing-home.test.tsx`.
- Pattern references: `docs/design/prp-142/src/b.html`, `shots/b-home-light.png`, `b-firstrun.png`.

### Item 6 - Map shell and home  [P]
- Model: sonnet. Review: required.
- Deliverable: `app/layouts/map/` (task rail with the five tasks and their counts, map layer toggles on the home, "Browse all pages" opening `AllPagesNav`, search field, the assistant side panel hosting the existing `CopilotDock` content with its not-configured state, centre pane for page routes) and `features/overview/homes/map/` (the estate home on `EstateMap`: KPI strip, clusters, legend, inspector built on the existing node panel with "Open full page" links, sources and daily-spend cards, the "Table view" link, the first-run state), `ready: true`.
- Owned files: `frontend/src/app/layouts/map/**`, `frontend/src/features/overview/homes/map/**`.
- Must NOT touch: as item 4; `features/map/**` (ask the orchestrator if `EstateMap` needs a prop), `features/copilot/**`.
- Depends on: items 1, 2 and 3.
- Acceptance criteria: the Map criteria above; the renderer chunk is requested after the shell's first paint and never on a page route unless the user opens the map; every canvas task has a keyboard path (search, focus a node from the result list, open the inspector, follow a link) and a table path; with the copilot off the panel shows the designed state, not an error; with reduced motion nothing moves.
- Tests: `app/layouts/map/map-shell.test.tsx`, `map-task-rail.test.tsx`, `features/overview/homes/map/map-home.test.tsx` (renderer mocked).
- Pattern references: `docs/design/prp-142/src/c.html`, `shots/c-home-dark.png`, `c-sources-light.png`, `c-firstrun.png`; `features/map/NodePanel.tsx`.

### Items 7 to 11 - Page-family adoption  [P]
Each of these items does the same work on its own folders: replace page-local headers, description paragraphs, KPI values, tables, status text and empty, loading and error states with the item 2 primitives; show every entity through `EntityName`; move caveats into `help`; give every empty state its next step; show 403 as "No access" and a switched-off component as "Not enabled" with its link; write no layout condition. Model: sonnet. Depends on: items 1 and 2 (item 8 also on 3). Each owns the e2e spec folders of its features. Acceptance for each: the names, page-top, KPI, status and empty-state criteria hold on every route of the family in each layout (one Playwright spec per family runs the checks over the family's route samples in three layouts); the family's existing unit and e2e tests pass; no request changes (parity test).

| Item | Family | Owned folders under `frontend/src/features/` | Specific points | Review |
|---|---|---|---|---|
| 7 | Cost and usage | `dashboards`, `reconciliation`, `finops`, `federation`, `reports` | KPI states on the cost, latency and coverage dashboards; the forecast page shows a designed state for the API's 409, not an error panel | none |
| 8 | Agents and map | `map` (page files, not `estate/`), `map-table`, `replay`, `recommendations`, `quality`, `evaluations` | the map page and the table link to each other; the table keeps its treegrid keyboard model and its native "Load more" allowlist entry | none |
| 9 | Catalog | `catalog`, `curation` | explorer and entity pages lead with names; registration, undeclared, stale and recertification pages get next-step empty states | none |
| 10 | Governance | `governance`, `interactions`, `audit`, `compliance`, `review`, `actions`, `gateways` | policies as sentences (a pure `policySentence(rule)` with a fallback), violations with a plain status phrase; action dialogs keep exact target, version and diff | required (action and approval dialogs) |
| 11 | Admin and platform | `admin` (all areas, including `sources`), `deploy`, `execution-control`, `mcp-admin`, `sandbox`, `workspaces`, `source-status` | `AdminTabs` text row removed, admin landing page becomes a section list with product words; System page leads with what works and what needs attention, technical names secondary; Connectors page: the four first sources as cards, a pending state instead of "status unavailable", the "Grant worker access" row state from PR #542 with reason, confirmation and the no-permission explanation; the first-run state | required (a write action surface) |

- Tests each item adds: `frontend/tests/e2e/<family>/layouts-<family>.spec.ts` and unit tests beside the changed pages; item 10 adds `governance/policy/policy-sentence.test.ts`; item 11 updates `admin/shared/shared.test.tsx`, `admin/sources/sources.test.tsx` and `tests/e2e/admin-sources/connectors.spec.ts` (delayed status response shows a skeleton, never "unavailable").
- Must NOT touch (all five): `frontend/src/app/**`, `frontend/src/design-system/**`, another family's folders, `features/overview/**`, `features/copilot/**`, `tests/e2e/a11y/**`, `tests/e2e/visual/**`.
- Pattern references: `features/source-status/NoDataEmptyState.tsx` (an empty state that knows the source state), `design-system/page/PageTemplate.tsx`.

### Item 12 - Hardening, default flip and the hosted walk
- Model: sonnet. Review: required.
- Deliverable: the built-in default becomes the clarification 3 layout; `classic`, the "UI style" menu group, `OverviewPage.tsx` and their tests are removed in one commit; the shared e2e and a11y specs rewritten for three layouts (`shell.spec.ts`, `aria-tree.a11y.spec.ts`, `keyboard-flows.a11y.spec.ts`, `themes.a11y.spec.ts`, `routes.a11y.spec.ts`, `routes-keyboard.a11y.spec.ts`, `demo-audit.spec.ts`, the Tab budgets); a switcher e2e (`layout-switch.spec.ts`: choose each layout, no navigation entry, route and domain kept, reload restores, old `styleId` maps); the cross-family checks as one spec over every route sample (`layout-rules.spec.ts`: no canonical id outside `entity-id`, page-top length, no "unknown" KPI, no pending "unavailable", every empty state has a link); the visual spec and its count test for the 105-image matrix, old images deleted, new ones generated in the pinned image; the hosted walk support updated so it opens "All pages" in Briefing and Map (`tests/hosted/nav-walk-support.ts`) and runs once per layout; an a11y note for the tester runbook in `docs/accessibility/` (unsigned); the changelog fragment; the hosted walk as the owner with evidence.
- Owned files: `frontend/src/app/Shell.tsx`, `UserMenu.tsx`, `app/layouts/registry.ts`, `app/layouts/classic/**` (delete), `design-system/layouts/**` (remove `classic`, set the default), `features/overview/{OverviewPage.tsx,overview.test.tsx,strings.ts,data.ts}`, `frontend/src/app/*.test.tsx`, `frontend/tests/e2e/*.spec.ts`, `frontend/tests/e2e/a11y/**`, `frontend/tests/e2e/visual/**`, `frontend/tests/hosted/**`, `frontend/tests/static/**`, `docs/accessibility/**` (one note), `docs/evidence/PRP-142/**`, `changelog.d/PRP-142-switchable-layouts-console-briefing-map.md`.
- Must NOT touch: feature pages (a defect found here goes back to the owning item's folder as a fix commit by the orchestrator, listed in the completion note).
- Depends on: items 1 to 11.
- Acceptance criteria: every PRP acceptance criterion; `visual:check` reports no drift and the count test passes at 105; axe 0 serious or critical over layouts x modes x packs; the hosted walk is recorded or written OPEN with the reason.
- Pattern references: `tests/e2e/visual/visual.spec.ts`, `tests/e2e/a11y/themes.a11y.spec.ts`, `tests/hosted/hosted-nav-walk.spec.ts`, PRP-140 item 3.

## Validation gates
```bash
pnpm --filter @neurosphere/frontend typecheck
pnpm --filter @neurosphere/frontend lint
pnpm --filter @neurosphere/frontend exec prettier --check <touched files>
pnpm --filter @neurosphere/frontend exec vitest run <the item's paths>
pnpm --filter @neurosphere/frontend exec vitest run
pnpm --filter @neurosphere/frontend build
NS_E2E_APP_PORT=<unique> NS_MOCK_API_PORT=<unique> pnpm --filter @neurosphere/frontend exec playwright test --project=chromium --reporter=line
NS_E2E_APP_PORT=<unique> NS_MOCK_API_PORT=<unique> pnpm --filter @neurosphere/frontend exec playwright test tests/e2e/a11y --reporter=line
pnpm --filter @neurosphere/frontend visual:check
python scripts/validate_planning.py
python scripts/prp_status.py --check
python scripts/prp_execution_plan.py --check
powershell -NoProfile -ExecutionPolicy Bypass -File ~/.claude/hooks/verify-gates.ps1 -Mode fast
powershell -NoProfile -ExecutionPolicy Bypass -File ~/.claude/hooks/verify-gates.ps1 -Mode full
```
Per item: typecheck, lint, the item's vitest paths and `verify-gates.ps1 -Mode fast`, in the item worktree. Per merge into the integration branch: the full vitest run and the Playwright commands, in the integration worktree, one run at a time. Item 12 only: delete `frontend/tests/e2e/visual/__screenshots__/*.png`, then `pnpm --filter @neurosphere/frontend visual:update` (Docker), then `visual:check`. `verify-gates.ps1 -Mode full` takes about an hour; run it once before the PR leaves draft, or state plainly that the full suites ran in CI only. Snyk code scan on new first-party code before each merge (0 new issues).

Manual checks (each layout, on `pnpm demo` and then on hosted): switch layouts from the account menu on a deep page; reload; walk home, map, table, catalog, an entity, policies, violations, Connectors (running and first run), an admin page; keyboard only from the skip link to a page action; zoom to 200 percent; a 480 px wide window.

## Risks and where the code contradicts a constraint
- **The map renderer is in the entry bundle today.** `appRoutes.ts:7` imports `../features/map`, whose `routes.tsx:3,9` imports `MapPage` eagerly, and the only `lazy` in the app is the demo gallery (`app/demo/index.tsx:29`). The constraint "not loaded in Console or Briefing until a map page is opened" needs item 3 first; unit tests that mock `features/map/renderer` by path must keep working with the lazy route.
- **Permission-gated navigation is not on `main` yet.** `derivedAccess.ts` and the per-entry `permission` fields exist only on the PR #541 branch. Building on `main` without it would re-create the role-claim gating in three shells. Hard prerequisite.
- **The shell imports feature code directly** (`Shell.tsx:29-30`: `CopilotDock`, `SandboxBanner`), and `Shell.tsx` branches on the style id in seven places (the `ops` checks at lines 248, 274, 288, 346, 451, 482 and 507). Layout shells must not copy that pattern into features; the static test guards `src/features`, and shells get density from `useUiLayout()`.
- **The product is scoped to one domain; the mockups show "All domains".** `useSelectedDomain` holds one id and the map hooks take one `domainId`. The Map and Console homes show the selected domain; an estate-wide view needs API work and is listed under "NOT building". The mockup's seven-domain picture is therefore one domain's clusters on hosted.
- **Attention and decision items come from several existing reads**, each with its own permission. An item whose read is forbidden or failed is left out, never shown as zero; the home says how many reads could not be loaded.
- **Switching layout remounts the page.** Unsaved form input and an open dialog on the page are lost on a switch; the URL, the selected domain and cached data are kept. Accepted and recorded; no page exposes a dirty-form signal today, so no warning is shown.
- **Baseline churn.** Item 1 must not change one pixel (94 images unchanged); item 12 replaces all of them. Any pixel change between those two points is a defect in the `classic` path.
- **Tab budgets and a11y snapshots** are brittle against new chrome; item 12 owns them, and layout items must not "fix" them in passing.
- **Hosted cannot be checked by an agent alone.** Deploys are operator-run and the walk needs the owner's sign-in. The hosted criterion stays OPEN until then; a green CI is not the definition of done.
- **Three shells are three places for a navigation rule to drift.** The contract test in item 1 (one model, landmarks, controls) and the cross-layout visibility test are the guard; a shell that filters entries itself fails review.

## Migration and rollback
No data, API or contract change. Stored state: `ns.theme` gains `layoutId`; an old record keeps working and its `styleId` maps once. Rollback before item 12 is switching the default back (it never left `classic`). After item 12, rollback is a revert of the item 12 commit (default, classic shell, baselines together), which restores `classic` with the layouts still selectable. A user stuck on a broken layout can switch from the account menu, which every shell must render (contract test).

## Live and open gates
- Hosted walk as the owner (definition of done): operator deploys, then the walk in three layouts. OPEN until evidenced under `docs/evidence/PRP-142/`. No `NS_LIVE_APPROVED` call is made by this PRP's code; the hosted Playwright walk is the existing manual gate (`frontend/playwright.hosted.config.ts`).
- Manual screen reader pass (NVDA or Narrator) over each shell: OPEN until a person has done it; axe is not a conformance claim.
- Headed map performance at 500 and 2000 nodes at the console: OPEN until measured; headless figures are not reported.
- Visual baselines are authoritative in the pinned Linux image only; a Windows run without Docker is "not run locally".

## Follow-up (separate PRP, not started here)
Server-side persistence of the layout choice, so it follows the user across browsers: a small per-user preferences read and write (`/api/v1/me/preferences`), contracts first, with the store's `applyDeploymentDefault` and `setLayout` as the only client seam. It needs a contract, a store, routes, authorization tests and an audit decision, which is why it is not folded into a frontend PRP. Also follow-ups: an estate-wide ("All domains") view; one availability read for switched-off components if clarification 11 finds none; a violet theme pack; a wave gate line for W24b in `scripts/prp_execution_plan.py`.

## NOT building
New routes, pages, permissions, API calls or contracts; one-click writes from the home pages; model-written briefings; a second map renderer or a client-side graph layout; per-layout pages or per-layout data hooks; a layout editor or user-arranged dashboards; server-side preferences; new theme packs, brand colours, web fonts or npm packages; changes to the copilot, the chart sandbox or the mock API server core; backend fixes tracked in #540.

## Definition of Ready check
- [x] Every item has owned files declared
- [x] Every item has acceptance criteria and pattern references
- [x] Gates are executable commands, not intentions
- [x] All clarification questions are decided (rows 2, 3 and 10 confirmed by the owner at plan approval, 2026-12-16)
- [x] Referenced paths verified in the worktree at `a7c19643`; files that exist only on the PR #541 branch are marked; new files are marked or listed under owns
- [x] PR #541 merged into `origin/main` (merged 2026-12-15, checked at plan approval)

## Execution state
| Item | Status | Branch/worktree | Notes |
|------|--------|-----------------|-------|
| 1 Layout contract, store, shell seam, switcher | merged | worktree-agent-a76e8a0715217936d | opus; review APPROVE; typecheck, lint, vitest 1900 pass (2 scanner tests needed a 30 s timeout under load), Playwright shell/aria-tree/keyboard 115 pass; Snyk 0 new; merge 16cb419d; 2026-12-16 |
| 2 Shared primitives | merged | worktree-agent-ad67114c4e749d28d | review APPROVE; typecheck, lint, vitest 763 touched pass; Snyk 0; merge 6dcbaeba; 2026-12-16 |
| 3 Map renderer split and estate canvas | merged | worktree-agent-ad63b5e2193aa41df | typecheck, lint, vitest 407 touched pass; entry chunk 2575 to 1512 kB, entry-chunk test pass; Snyk 0; merge d7ecab8c; 2026-12-16 |
| 4 Console shell and home | merged | worktree-agent-aa8d2fe7de5415ec6 | review APPROVE; typecheck, lint pass; merge 59c3d080; classic a11y specs 80 pass after seeding pin; 2026-12-16 |
| 5 Briefing shell and home | merged | worktree-agent-a9b8bcb4f4f8e0055 | review APPROVE; typecheck pass; merge 6196c981; 2026-12-16 |
| 6 Map shell and home | merged | worktree-agent-a682fea3cc2b74b27 | review APPROVE; typecheck, lint, build pass; renderer only in the lazy motion chunk; merge 0b726f36; full vitest 2108 of 2112, the 4 pass alone (load timeouts); 2026-12-16 |
| 7 Cost and usage pages | merged | worktree-agent-a27d00b10ff393847 | typecheck 0, lint 0, vitest 183/183 family; Playwright family + 3-layout spec pass after fix 4907d17d; merge 06bd2f49 |
| 8 Agents and map pages | merged | worktree-agent-ab0aa4a1c326c3e29 | typecheck 0, lint 0, vitest 318/318 family; Playwright map-live 34/34 alone, 3-layout spec pass after fix 4907d17d; merge 0df614f1 |
| 9 Catalog pages | merged | worktree-agent-a0478a3b64535dcfe | typecheck 0, lint 0, vitest 151/151 family; Playwright catalog family + 3-layout spec 79/79; merge cee4ab81 |
| 10 Governance pages | merged | worktree-agent-af3204610c4eddc14 | review APPROVE; typecheck 0, lint 0, vitest 187/187 governance; Playwright governance family + 3-layout spec pass after orchestrator fix; merge b90fb949 |
| 11 Admin and platform pages | merged | worktree-agent-ad89759df59c410a2 | review APPROVE; typecheck 0, lint 0, vitest 295/296 family (1 load timeout, 5/5 alone); full vitest after merge 2270/2272 then fix (513/513 on affected suites); merge 9cee1054 |
| 12 Hardening, default flip, hosted walk | merged | worktree-agent-a1e1c20779163f3ac | review APPROVE; typecheck 0, lint 0, vitest 2257/2258 (baseline count test, fixed by the 105 images); 105 baselines generated in the pinned image; merge 9330992a; hosted walk OPEN (needs a deployed build) |

## Completion note (filled at ship)
- Date, PR: 2026-12-16, PR #550, squash commit `ae260bcc` on `main`. Admin-merged under the owner's standing merge rule with CI green on head `d0be0346` (33 checks pass, 2 skipped by path filter).
- Layout names and default as confirmed by the owner: Console, Briefing, Map; built-in default Briefing; the Map accent uses the active theme pack colour (owner answers of 2026-12-16).
- Final baseline count: 105 (generated in the pinned image; count test passes).
- Evidence for the ticked criteria: AC1 and AC2 `frontend/tests/e2e/layout-switch.spec.ts` and `frontend/src/design-system/theme.test.tsx`; AC3 `frontend/src/app/providers-theme.test.tsx`, `config.test.ts`; AC4 `frontend/src/app/theme-requests.test.tsx` and `frontend/tests/static/no-layout-branching.test.ts`; AC5 `frontend/src/app/layout-shell-contract.test.tsx` and the shell tests of each layout; AC6 `app/layouts/console/*.test.tsx`, `features/overview/homes/console/console-home.test.tsx`; AC8 `app/layouts/map/*.test.tsx`, `features/overview/homes/map/map-home.test.tsx`, `admin/sources/sources.test.tsx`; AC9, AC10 and AC11 `frontend/tests/e2e/layout-rules.spec.ts` over every route sample in each layout, plus the per-family empty-state link tests and the first-run baselines; AC12 `admin/shared/shared.test.tsx`, `tests/e2e/admin-sources/connectors.spec.ts`. All ran green in CI on the head commit.
- Deviations:
  - The clickable mockup sources are not in the repo (CodeQL flagged the mockup HTML). `docs/design/prp-142/` holds the screenshots and a README; the originals stay outside git.
  - Items 2 and 3 were merged back to back and tested together; items 5 and 6 were gated on the integration branch after merge.
  - The Sources feed drawing is on the Connectors page in every layout, not only in Map: feature pages may not branch on the layout. The cards carry the same information.
  - A stored interim `classic` layout falls back to Briefing, also when a legacy `styleId` is stored beside it.
  - Orchestrator fixes outside the owning item (found by browser runs the implementers could not make): `HelpPopover` mounts its popover only while open (axe `aria-hidden-focus`); owner, requester and principal ids moved into the id slot (`recommendations`, `governance/policy/ExceptionsPage.tsx`, `admin/identity`, `admin/shared/AdminStates.tsx`); `NoDataEmptyState` keeps a page-supplied link while the status loads; catalog import summary; violation detail "no exceptions" line; catalog "Open" link wrap; `openSample` uses `route.fallback`; the keyboard-flow arrow limit.
  - `verify-gates.ps1 -Mode full` was not run locally; the full suites ran in CI. The last local full browser run reached 1382 tests with 2 failures caused by stale mock state (both pass on a fresh mock). Local full vitest runs showed 1 to 4 load timeouts per run in varying files (#554).
- Descoped items: none.
- OPEN gates: the hosted walk as the owner (needs an operator deploy of a build containing `ae260bcc`; issue #540 stays open); the human keyboard and screen reader test (#555; the tester note is unsigned); headed map performance on real hardware (#556). No live gate ran (`NS_LIVE_APPROVED` not set).
- Env vars for the operator: none (`defaultLayout` is a `config.json` field, not an environment variable).
- Follow-up issues: #551 (compliance figure per policy), #552 (one availability read), #553 (violet pack, server-side preference, estate-wide map, assistant column, sentence detail), #554 (local test reliability), #555 (human accessibility test), #556 (renderer network assertion, map at scale).

### Acceptance criteria not met
No operator decision is recorded for these beyond the standing merge rule; the owner should confirm or reopen.

- **AC7 (Briefing: each policy as a sentence with its compliance figure).** Measured: the sentence is shown for all nine rule kinds, with no compliance figure. Target: sentence and figure. Reason: no existing read returns a figure per policy and this PRP adds no API call. Decision: shipped without the figure, 2026-12-16, pending owner confirmation. Follow-up: #551.
- **AC13 (Accessibility in each layout).** Measured: axe 0 serious or critical across layouts, colour modes and packs; keyboard-flow specs pass per layout; one `main`, one Primary navigation and one `h1` asserted on every route sample. Not measured: a human keyboard and screen reader pass; reduced motion on the sheet, the palette and the feed drawing. Target: all of it. Decision: shipped on the automated evidence, 2026-12-16, pending owner confirmation. Follow-up: #555.
- **AC14 (Performance: renderer not requested off the map).** Measured: the production entry chunk does not contain the renderer (`tests/static/entry-chunk-no-map.test.ts`, entry chunk 2,575 kB to about 1,512 kB); a one-off browser check during wave C saw the renderer requested only on the Map home. Not measured: a committed network assertion on `/`, `/catalog` and `/admin/sources/connectors`, and "after first paint" in Map. Decision: shipped on the static test, 2026-12-16, pending owner confirmation. Follow-up: #556.
- **AC15 (Map scale at 500 and 2000 nodes).** Measured: the level-of-detail and clustering rules in unit tests (`features/map/estate/estate-map.test.tsx`). Not measured: usability at 500 and 2000 nodes in a headed browser on real hardware (headless runs use software rendering). Decision: shipped on the unit evidence, 2026-12-16, pending owner confirmation. Follow-up: #556.
- **AC16 (Hosted walk, the definition of done).** Measured: not run. Target: the owner's account walks each layout on the hosted site, recorded under `docs/evidence/PRP-142/`. Reason: deploys are operator-run and no build containing this PRP is deployed. Decision: OPEN as the criterion itself provides, 2026-12-16. Follow-up: #540 (stays open).
