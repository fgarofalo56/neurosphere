### Added
- Route `POST /api/v1/governance/decide`: a registered producer asks, for one of its own catalog agents, whether a model call, tool use or data access matches a published policy at the `sdk` point, and gets `allow`, `deny` or `audit` with policy and rule ids only (PRP-114).
- Route `GET /api/v1/governance/decide/status` (`govpolicy.read` on the customer-control domain): per-producer decision counters, including fail-open answers reported by guards (PRP-114).
- `neurosphere_agent.guard` in the Python agent SDK: `check_model`, `check_tool`, `check_data_access`, `require_allowed` and `guard_stats`, with a bounded answer cache and a failure mode (`fail_open` by default, `fail_closed` by option or `NS_AGENT_GUARD_FAILURE_MODE`). The guard is advice, not a security boundary (PRP-114).
- Component `governance_decide` and setting `NS_GOVERNANCE_DECIDE_ENABLED` (default true) (PRP-114).

### Security
- A producer may ask only about agents under its own sources; other customers', clouds', sources' and unknown agents get one identical 403 `subject_not_permitted` body. Subjects outside the agent's domain are left out of matching and only counted (PRP-114).
- Decisions have their own per-producer rate limit (`decide_rate_limit_per_minute`, default 600) and never spend the ingest budget (PRP-114).
