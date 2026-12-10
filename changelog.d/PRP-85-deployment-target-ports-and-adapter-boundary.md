### Added
- ADR-0010 multi-cloud hosting (PRP-85, PR #516). It records the owner decisions of 2026-11-16: a deployment-target axis beside the cloud boundary, one portable backend set, and D-3 to D-12. It also covers the per-port mapping, licence notes, the platform-outputs outline, the threat-model delta, the Azure-only features that degrade, and the OPEN list.
- `NS_PLATFORM` setting (`azure` default, `aws`, `gcp`, `kubernetes`), with `DeploymentTarget`, `PlatformProfile` and `Settings.platform_profile`. Loading fails when `NS_CLOUD=government` is combined with any platform other than `azure`.
- `neurosphere_core.platform.ports`: vendor-neutral `EventPublisher`, `SecretReader`, `TokenProvider` and `TelemetryExporterFactory` Protocols, each with an in-memory reference implementation. The package also re-exports the existing neutral store, search, model, judge, SIEM and analytics Protocols.
- `neurosphere_core.platform.registry` (`PortName`, `BackendRegistry` with the `neurosphere.backends` entry-point group), `neurosphere_core.platform.errors`, the machine-readable port inventory `neurosphere_core.platform.inventory.PORTS`, and the `PlatformOutputs` model and schema. The outputs model holds names only and refuses secret-looking fields.
- Generated port page `docs/dev/platform-ports.md` and the RPO/RTO skeleton `docs/ops/rpo-rto.md`. Every RPO/RTO value is an unmeasured target.
- `tests/architecture`: an AST import-boundary test that fails on a new vendor SDK import outside adapter paths, with a deletion-only `KNOWN_LEAKS` ratchet (52 entries, each naming the PRP that removes it).

### Changed
- `docs/PRD.md`, `PRP.md`, `docs/ARCHITECTURE.md`, `CLAUDE.md` and `AGENTS.md` now put hosting on Azure, AWS, GCP and on-prem Kubernetes in scope by owner decision. On-prem includes an air-gapped, non-classified install. The original PRD sections 5a-5g are restored alongside v1.2, and Government stays Azure-only. Azure behaviour is unchanged.
