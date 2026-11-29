### Added
- Governance policy pages (PRP-106) under the Governance navigation group: Policies
  (`/governance/policies`), the policy page (rules, versions, a version diff and bindings with
  each point's capability statement; `sdk` always reads "cooperative, not a control"), a typed
  draft editor with one bounded form per rule kind and no free-text rule field, Violations and the
  violation page (evidence links to the catalog, the interaction explorer metadata view and audit;
  no interaction content is fetched), and Policy exceptions.
- Publish and retire from the policy page draft executor intents through the PRP-105 routes and
  show the returned intent; the policy keeps the status the server reports (advisory until
  PRP-108).
- Exception requests from an open violation open a `policy_exception` review item; decisions stay
  in the review queue (`catalog.curate`, no self-review).
- Draft saves use `If-Match`; a concurrent save shows "changed by someone else, reload" on 409
  `stale_version` and never overwrites.
- Mock API module `governance-policy` with stable fixture ids for later specs, axe samples and
  real-stack route entries for the six routes.
