# Tester note: the three layouts (PRP-142)

Status: OPEN (unsigned). This note adds to `tester-runbook.md`; it does not replace it, and no agent has signed any row. The automated checks named below are a pre-check, not a human test: they catch missing names, roles and focus moves, and they cannot tell a tester what a screen reader says or whether the page makes sense.

## What changed for a tester

The app has three layouts instead of one shell. Each shows the same pages and the same permissions; they differ in how the chrome and the home are drawn. Briefing is the built-in default, so a first visit starts there. The old single layout (classic) is gone.

| Layout | Home | Navigation | Preferred mode |
|---|---|---|---|
| Console | KPI strip and panels | an icon rail (one button per area) and the page list of the chosen area, always visible | dark |
| Briefing | one sentence about the estate, four figures, decisions, spending | a top bar; the "All pages" button opens a modal sheet with every page | light |
| Map | the estate map with a side panel (inspector, legend, cards) | a task rail (five tasks); "Browse all pages" opens a modal drawer with every page | dark |

An administrator can set the deployment default layout. Each user can override it for themselves.

## Where the switcher is

Open the account menu (the button named "Account: <role>" at the top right) and choose a layout from the **Layout** group (Console, Briefing, Map). Choosing one swaps the shell in place: the page, the query string and the selected domain stay, and focus moves to the main content. The choice is stored in the browser and restored on reload. There is no navigation entry for layouts.

Run every pass below once in each layout. Switch mode (light, dark, high contrast) from the same menu.

## Keyboard checks per layout

All layouts: the first Tab stop is "Skip to main content" and Enter lands in the main content. Focus is always visible. Escape closes any sheet, drawer or menu and returns focus to the control that opened it.

- Console: Tab reaches the rail as one stop. Up and Down (and Home and End) move between areas. Enter on an area shows its pages in the list; Tab then walks the pages. Under 720 px the navigation is behind an "Open navigation" button.
- Briefing: Tab walks the top bar. Enter on "All pages" (under 720 px, "Menu") opens the sheet; focus stays inside it until it closes. Group headers open and close with Enter and Space; the group of the current page cannot be closed. Following a link closes the sheet.
- Map: Tab walks the task rail, then "Browse all pages", which opens the drawer with the same group behaviour. The map canvas is not a keyboard target: use the table below.

## Screen reader checks per layout

- One navigation landmark named "Primary" and one main landmark in every layout.
- Console: the rail is a group named "Areas"; each button is named after its area and says whether it is pressed.
- Briefing and Map: the opened sheet or drawer is a dialog named "All pages" (Briefing under 720 px: "Menu"); each group is named, with a header button that says expanded or collapsed; the current page link says "current page".
- The page title is one level-one heading. The line under it is one short sentence.
- Switching layout moves focus to the main content; listen for that move and for the new landmarks.

## Canvas-free equivalents of the Map home

The map is WebGL and cannot be read by a screen reader. Every fact on it is available without the canvas:

- "View as table" on the Map home and `/map/table` give the estate as a treegrid (Up, Down, Left, Right, Home, End, Enter), with coverage and truncation stated in text.
- The inspector beside the canvas names the selected node, its facts and its connected nodes as text, and links to the cost, latency, recommendations and replay pages for that node.
- The task rail counts (waiting for review, sources needing attention) are words, never colour alone.

A tester on the Map layout should do the whole pass without the canvas and say if any fact was reachable only through it.

## What the automated pre-check covers

`routes.a11y.spec.ts`, `themes.a11y.spec.ts` and `routes-keyboard.a11y.spec.ts` run axe and key walks across the three layouts (every route in Briefing, a ten-route sample in Console and Map), the theme packs and the three modes. `layout-rules.spec.ts` checks the page rules in every layout (one heading and one main, a one-sentence summary, no raw ids, no "unknown", every empty state names a next step). `layout-switch.spec.ts` checks the switcher. None of these replaces a person using a keyboard and a screen reader.

## Sign-off

Sign-off blocks stay in `keyboard-checklist.md` and `screen-reader-checklist.md`; only a human tester fills them in. Record the layout next to the browser and screen reader versions.
