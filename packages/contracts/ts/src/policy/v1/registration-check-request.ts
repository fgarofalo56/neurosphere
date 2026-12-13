/*
 * GENERATED - do not edit.
 * Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
 * Regenerate: python packages/contracts/scripts/generate.py
 * Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
 */

/**
 * A CI pipeline's question whether an agent or agent version is registered and in good standing (PRP-110; a policy read, served by PRP-129). Carries no scope field: cloud, customer and domain come from the server-derived identity. At least one of agent_id and agent_version_id must be set (Python validator check_registration_check_subject in tests/contracts/validators.py; JSON Schema anyOf-required rules are dropped by the generator). Nullable fields default to null.
 */
export type RegistrationCheckRequest = {
  [k: string]: unknown | undefined;
} & {
  /**
   * Contract version of the document; major 1 for every catalog v1 schema.
   */
  schema_version: string;
  /**
   * Agent canonical id.
   */
  agent_id?: CanonicalId | null;
  /**
   * Agent version canonical id.
   */
  agent_version_id?: CanonicalId | null;
  /**
   * Semantic version the pipeline is about to ship.
   */
  semver?: string | null;
  /**
   * Digest of the configuration the pipeline is about to ship.
   */
  config_hash?: string | null;
  /**
   * Deployment environment; the same vocabulary as TelemetryEvent.environment.
   */
  environment: "production" | "staging" | "development" | "test" | "sandbox" | "unknown";
  pipeline: RegistrationCheckPipeline;
};
/**
 * Canonical ID grammar cloud:customer:source:type:id. cloud is commercial or government; customer, source and type are lowercase [a-z0-9._-]; id is lowercase [a-z0-9._-] plus '/' and '='; no segment may contain ':'. Corpus: id-corpus.json. Python validator validate_canonical_id_fullmatch re-checks with re.fullmatch because Python re.search lets '$' match before a trailing newline.
 */
export type CanonicalId = string;

/**
 * The CI run that asks.
 *
 * This interface was referenced by `undefined`'s JSON-Schema
 * via the `definition` "pipeline".
 */
export interface RegistrationCheckPipeline {
  provider: "github_actions" | "azure_devops" | "jenkins" | "other";
  run_ref: string;
}
