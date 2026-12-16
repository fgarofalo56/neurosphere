# PRP-142 design references

The three directions the owner reviewed on 2026-12-15 and chose to ship as user-selectable layouts.

| Direction | Layout | Screenshots |
|---|---|---|
| A | Console | `shots/a-*.png` |
| B | Briefing | `shots/b-*.png` |
| C | Map | `shots/c-*.png` |

Each direction has ten screenshots: home, map, catalog, governance and sources in light and dark, and the first-run state (`*-firstrun.png`).

The clickable HTML mockups are not kept in git. They are throwaway prototype code with unescaped
string templates, which the repository's code scanning rightly flags, and they are not product
code. The screenshots are the reference. The implementation is under `frontend/src/app/layouts/`
and `frontend/src/features/overview/homes/`.

`availability-decision.md` records the decision for clarification 11 of the PRP (which pages can be
hidden when a deployment has a component switched off).
