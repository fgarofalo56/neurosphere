### Added
- Navigation groups open and close (PRP-140, PR #526). Platform and Admin start closed, the group of the current page is always open, and each browser remembers the other choices (`ns.nav-groups` in local storage, written only when a group is toggled). Group headers are buttons that work from the keyboard and announce their state.

### Changed
- The side navigation has nine groups instead of six: Review & curation, Platform and Admin are split out of Governance, and "Find an agent" moves from Quality to Agents. No label, route or permission changed.
