# neurosphere-connector-entra-identity

Estate connector for Entra workload identities (kind `entra_identity`, mode `read`, PRP-118). For the
run-as identities in scope only, it reads the service principal, its app role assignments,
optionally its delegated permission grants and directory roles (Microsoft Graph v1.0), and its Azure
role assignments at the scopes the operator lists (ARM). It never lists users, groups or service
principals of the tenant and never writes to Entra or Azure.

The verified endpoints, permissions and per-cloud hosts are in
`docs/connectors/verification/entra-identity.md`; operator setup (managed identity, admin consent,
role assignments) is in `docs/runbooks/agent-identity.md`. The connector hands observations to the
identity projection in the worker (`neurosphere_workers.projections.identity`), which writes the
`entitled_to` edges and the collection state.
