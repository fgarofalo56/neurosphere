### Added
- Three switchable layouts, Console, Briefing and Map, each with its own shell and home, chosen per user from the account menu (PRP-142).
- A deployment default layout (`defaultLayout`), overridable by each user (PRP-142).
- Tester note for the three layouts: `docs/accessibility/prp-142-layouts-tester-note.md` (unsigned; an automated pre-check is not a human test) (PRP-142).

### Changed
- Briefing is the built-in default layout. A stored old UI style maps once (ops-console to Console, enterprise-fluent to Briefing) and is not rewritten until the user chooses (PRP-142).
- The browser suites run each layout: the axe and keyboard matrices, the shell, the overview and a new layout switch and page-rules spec; the visual baselines are re-planned as 105 images across the layouts (PRP-142).
- A user who cannot open Admin is told to ask an administrator instead of being linked to Connectors from the Briefing first run and the sandbox page (PRP-142).

### Removed
- The classic single shell, its overview page and its tiles, and the separate UI style choice (PRP-142).
