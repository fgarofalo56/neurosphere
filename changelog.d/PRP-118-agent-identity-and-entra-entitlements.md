### Added
- Run-as identities: `POST /api/v1/catalog/identity/domains/{domain}/run-as` (`catalog.curate`) declares the workload identity an agent, agent version, tool, service or MCP server runs as; the identity id is derived from cloud, customer and client id or resource id (PRP-118).
- `GET /api/v1/catalog/identity/domains/{domain}/subjects/{entity_id}` (`data.read`, audited read `catalog.identity_read`) returns a subject's run-as identities, entitlements and collection state (PRP-118).
- The `entra_identity` connector is built: for declared run-as identities only, it reads the service principal, app role assignments, optional delegated grants and directory roles (Microsoft Graph) and Azure role assignments at configured scopes (ARM), in Commercial and Government (PRP-118).
- The worker identity projection writes one `entitled_to` edge per entitlement with plane and access, ends entitlements a complete run no longer sees, and records the collection state on the identity (PRP-118).
- A "Runs as" field on the registration form and a run-as identity panel on the entity page (PRP-118).

### Changed
- The generic catalog create, import and update routes refuse `workload_identity` entities with reason `identity_route_required` (PRP-118).

### Security
- An unknown role maps to `admin` with `unmapped_role`, never `read`; grants whose target is not a catalog entity are counted and never create an entity; tokens, headers and vendor response bodies never reach logs, status documents, audit records or stored documents (PRP-118).
