import { VALIDATION_STRINGS as V } from "../editorStrings";

/**
 * Pure bounds checks and (de)serialisation of rule parameters (PRP-106 item 3). The bounds mirror
 * the PRP-99 JSON Schema (`packages/contracts/schemas/policy/v1/policy-definition.schema.json`
 * and the common schemas it references); the server checks the same bounds again. Nothing here
 * has an expression, rule-text or code field: every parameter is an enum, a bounded number, a
 * boolean, or a bounded token list with the schema's declared pattern.
 *
 * Drafts keep numbers as the text typed so a half-typed value is representable; `toParams`
 * converts to the wire form and is only called on drafts that validate clean.
 */

export type Errors = Readonly<Record<string, string>>;

// -- Schema vocabulary -----------------------------------------------------------------------------

export const SLUG = /^[a-z0-9][a-z0-9._-]{0,63}$/;
export const TAG = /^[a-z0-9][a-z0-9._-]{0,62}$/;
export const ENTITY_TYPE = /^[a-z][a-z0-9_]{0,63}$/;
export const TOKEN = /^[a-z0-9][a-z0-9._-]*$/;
export const RECORD_ID = /^[A-Za-z0-9._:-]{1,128}$/;
export const CANONICAL_ID =
  /^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._/=-]+$/;
export const HTTPS_URL = /^https:\/\/[A-Za-z0-9.-]+(:[0-9]{1,5})?(\/[A-Za-z0-9._~%-]{1,128})*\/?$/;

export const SEVERITIES = ["low", "medium", "high", "critical"] as const;
export const MODES = ["off", "audit", "enforce"] as const;
export const ENVIRONMENTS = [
  "production",
  "staging",
  "development",
  "test",
  "sandbox",
  "unknown",
] as const;
export const SENSITIVITY_CATEGORIES = [
  "pii",
  "phi",
  "cui",
  "pci",
  "financial",
  "biometric",
  "credentials",
  "export_controlled",
  "legal_privileged",
  "other",
] as const;
export const GEOGRAPHIES = [
  "eu_eea",
  "uk",
  "switzerland",
  "united_states",
  "canada",
  "asia_pacific",
  "latin_america",
  "middle_east_africa",
  "other",
] as const;
export const DETECTED_CATEGORIES = [
  "private_key",
  "jwt",
  "bearer_token",
  "cloud_access_key",
  "vendor_api_key",
  "connection_string",
  "url_with_credentials",
  "password_assignment",
  "payment_card",
  "iban",
  "us_ssn",
  "email_address",
  "phone_number",
  "ip_address",
  "mac_address",
  "guid",
  "customer_dictionary_term",
  "customer_identifier_pattern",
  "other",
] as const;
export const CONTENT_PARTS = [
  "prompt",
  "response",
  "tool_input",
  "tool_output",
  "system_instructions",
] as const;
export const REGISTRATION_ENTITY_TYPES = [
  "agent",
  "tool",
  "model_deployment",
  "mcp_server",
  "service",
] as const;
export const ACCESS_KINDS = ["read", "write", "read_or_write"] as const;
export const ALLOWED_WHEN = ["agent_version_approved", "exception_only"] as const;
export const ON_BREACH = ["alert", "propose_cap_change"] as const;
export const ATTESTATION_KINDS = ["owner_recertification", "agent_attestation"] as const;

/** Bounds per parameter, as in the schema. */
export const LIMITS = {
  ruleCount: { min: 1, max: 32 },
  displayName: { max: 128 },
  documentUrl: { max: 512 },
  appliesTo: { entityTypes: 8, tags: 16, environments: 6, entityIds: 64 },
  modelAllowList: { models: 64, deployments: 64, name: 128, version: 128 },
  dataSensitivity: { categories: { min: 1, max: 10 } },
  residency: { geographies: 16, regions: 64 },
  budget: { thresholdPercent: { min: 1, max: 1000 } },
  requiredOwner: { minOwners: { min: 1, max: 5 } },
  requiredAttestation: { maxAgeDays: { min: 1, max: 730 } },
  requiredApproval: { entityTypes: { min: 1, max: 8 } },
  contentRule: {
    categories: { min: 1, max: 16 },
    minCount: { min: 1, max: 100000 },
    parts: 5,
    windowMinutes: { min: 1, max: 10080 },
  },
  registration: { entityTypes: { min: 1, max: 5 }, graceHours: { min: 0, max: 720 } },
} as const;

export const SCHEMA_DEFAULTS = {
  minOwners: "1",
  requireActiveOwner: true,
  blockActivation: true,
  entityTypes: ["agent_version"],
  minCount: "1",
  windowMinutes: "60",
  graceHours: "24",
} as const;

// -- Generic checks ----------------------------------------------------------------------------------

/** A whole number within [min, max] typed as text; the empty string is `required`. */
export function checkInteger(
  text: string,
  min: number,
  max: number,
  optional = false,
): string | undefined {
  const trimmed = text.trim();
  if (trimmed === "") return optional ? undefined : V.required;
  if (!/^-?\d+$/.test(trimmed)) return V.wholeNumber;
  const value = Number(trimmed);
  return value < min || value > max ? V.between(min, max) : undefined;
}

export interface ListBounds {
  readonly min?: number;
  readonly max: number;
  readonly pattern?: RegExp;
  readonly maxLength?: number;
}

/** Bounds of a list of tokens: count, per-item pattern and length, and uniqueness. */
export function checkTokenList(
  name: string,
  items: readonly string[],
  bounds: ListBounds,
): Record<string, string> {
  const out: Record<string, string> = {};
  const min = bounds.min ?? 0;
  if (items.length < min) out[name] = V.atLeastItems(min);
  if (items.length > bounds.max) out[name] = V.atMostItems(bounds.max);
  const seen = new Set<string>();
  items.forEach((raw, index) => {
    const item = raw.trim();
    const key = `${name}.${index}`;
    if (item === "") out[key] = V.required;
    else if (bounds.maxLength !== undefined && item.length > bounds.maxLength) {
      out[key] = V.maxLength(bounds.maxLength);
    } else if (bounds.pattern !== undefined && !bounds.pattern.test(item)) out[key] = V.pattern;
    else if (seen.has(item)) out[key] = V.duplicate;
    seen.add(item);
  });
  return out;
}

/** Bounds of a selection of enum values (checkbox group). */
export function checkSelection(
  name: string,
  items: readonly string[],
  allowed: readonly string[],
  min: number,
  max: number,
): Record<string, string> {
  if (items.length < min) return { [name]: V.atLeastItems(min) };
  if (items.length > max) return { [name]: V.atMostItems(max) };
  if (items.some((i) => !allowed.includes(i))) return { [name]: V.pattern };
  return {};
}

const trimAll = (items: readonly string[]): string[] => items.map((i) => i.trim());

function texts(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

function numText(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value) ? String(value) : "";
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function bool(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

function obj(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

// -- applies_to --------------------------------------------------------------------------------------

export interface AppliesToDraft {
  readonly entity_types: readonly string[];
  readonly tags: readonly string[];
  readonly environments: readonly string[];
  readonly entity_ids: readonly string[];
}

export const emptyAppliesTo = (): AppliesToDraft => ({
  entity_types: [],
  tags: [],
  environments: [],
  entity_ids: [],
});

export function appliesToFrom(value: unknown): AppliesToDraft {
  const o = obj(value);
  return {
    entity_types: texts(o["entity_types"]),
    tags: texts(o["tags"]),
    environments: texts(o["environments"]),
    entity_ids: texts(o["entity_ids"]),
  };
}

export function validateAppliesTo(draft: AppliesToDraft): Errors {
  const A = LIMITS.appliesTo;
  return {
    ...checkTokenList("entity_types", draft.entity_types, {
      max: A.entityTypes,
      pattern: ENTITY_TYPE,
      maxLength: 64,
    }),
    ...checkTokenList("tags", draft.tags, { max: A.tags, pattern: TAG }),
    ...checkSelection("environments", draft.environments, ENVIRONMENTS, 0, A.environments),
    ...checkTokenList("entity_ids", draft.entity_ids, {
      max: A.entityIds,
      pattern: CANONICAL_ID,
      maxLength: 512,
    }),
  };
}

export function appliesToParams(draft: AppliesToDraft): Record<string, unknown> {
  return {
    entity_types: trimAll(draft.entity_types),
    tags: trimAll(draft.tags),
    environments: [...draft.environments],
    entity_ids: trimAll(draft.entity_ids),
  };
}

// -- Per-kind drafts ---------------------------------------------------------------------------------

export interface ModelDraft {
  readonly model_name: string;
  readonly model_version: string;
}
export interface ModelAllowListDraft {
  readonly models: readonly ModelDraft[];
  readonly deployment_ids: readonly string[];
}
export interface DataSensitivityDraft {
  readonly categories: readonly string[];
  readonly access: string;
  readonly allowed_when: string;
}
export interface ResidencyDraft {
  readonly geographies: readonly string[];
  readonly regions: readonly string[];
}
export interface BudgetDraft {
  readonly budget_record_id: string;
  readonly threshold_percent: string;
  readonly on_breach: string;
}
export interface RequiredOwnerDraft {
  readonly min_owners: string;
  readonly require_active_owner: boolean;
}
export interface RequiredAttestationDraft {
  readonly attestation_kind: string;
  readonly max_age_days: string;
}
export interface RequiredApprovalDraft {
  readonly entity_types: readonly string[];
  readonly block_activation: boolean;
}
export interface ContentRuleDraft {
  readonly detected_categories: readonly string[];
  readonly min_count: string;
  readonly parts: readonly string[];
  readonly window_minutes: string;
}
export interface RegistrationDraft {
  readonly entity_types: readonly string[];
  readonly grace_period_hours: string;
}

export type ParamsDraft =
  | ModelAllowListDraft
  | DataSensitivityDraft
  | ResidencyDraft
  | BudgetDraft
  | RequiredOwnerDraft
  | RequiredAttestationDraft
  | RequiredApprovalDraft
  | ContentRuleDraft
  | RegistrationDraft;

// model_allow_list
export const modelAllowListDefaults = (): ModelAllowListDraft => ({
  models: [],
  deployment_ids: [],
});
export function modelAllowListFrom(params: unknown): ModelAllowListDraft {
  const o = obj(params);
  const models = Array.isArray(o["allowed_models"]) ? o["allowed_models"] : [];
  return {
    models: models.map((m) => ({
      model_name: str(obj(m)["model_name"]),
      model_version: str(obj(m)["model_version"]),
    })),
    deployment_ids: texts(o["allowed_deployment_ids"]),
  };
}
export function validateModelAllowList(d: ModelAllowListDraft): Errors {
  const L = LIMITS.modelAllowList;
  const out: Record<string, string> = {};
  if (d.models.length > L.models) out["models"] = V.atMostItems(L.models);
  const seen = new Set<string>();
  d.models.forEach((m, i) => {
    const name = m.model_name.trim();
    const version = m.model_version.trim();
    if (name === "") out[`models.${i}.model_name`] = V.required;
    else if (name.length > L.name) out[`models.${i}.model_name`] = V.maxLength(L.name);
    if (version.length > L.version) out[`models.${i}.model_version`] = V.maxLength(L.version);
    const key = `${name}\u0000${version}`;
    if (seen.has(key) && name !== "") out[`models.${i}.model_name`] = V.duplicate;
    seen.add(key);
  });
  return {
    ...out,
    ...checkTokenList("deployment_ids", d.deployment_ids, {
      max: L.deployments,
      pattern: CANONICAL_ID,
      maxLength: 512,
    }),
  };
}
export function modelAllowListParams(d: ModelAllowListDraft): Record<string, unknown> {
  return {
    allowed_models: d.models.map((m) => ({
      model_name: m.model_name.trim(),
      model_version: m.model_version.trim() === "" ? null : m.model_version.trim(),
    })),
    allowed_deployment_ids: trimAll(d.deployment_ids),
  };
}

// data_sensitivity_access
export const dataSensitivityDefaults = (): DataSensitivityDraft => ({
  categories: [],
  access: "read",
  allowed_when: "agent_version_approved",
});
export function dataSensitivityFrom(params: unknown): DataSensitivityDraft {
  const o = obj(params);
  return {
    categories: texts(o["sensitivity_categories"]),
    access: str(o["access"]) || "read",
    allowed_when: str(o["allowed_when"]) || "agent_version_approved",
  };
}
export function validateDataSensitivity(d: DataSensitivityDraft): Errors {
  const out: Record<string, string> = {
    ...checkSelection(
      "categories",
      d.categories,
      SENSITIVITY_CATEGORIES,
      LIMITS.dataSensitivity.categories.min,
      LIMITS.dataSensitivity.categories.max,
    ),
  };
  if (!(ACCESS_KINDS as readonly string[]).includes(d.access)) out["access"] = V.required;
  if (!(ALLOWED_WHEN as readonly string[]).includes(d.allowed_when)) {
    out["allowed_when"] = V.required;
  }
  return out;
}
export function dataSensitivityParams(d: DataSensitivityDraft): Record<string, unknown> {
  return {
    sensitivity_categories: [...d.categories],
    access: d.access,
    allowed_when: d.allowed_when,
  };
}

// residency
export const residencyDefaults = (): ResidencyDraft => ({ geographies: [], regions: [] });
export function residencyFrom(params: unknown): ResidencyDraft {
  const o = obj(params);
  return { geographies: texts(o["allowed_geographies"]), regions: texts(o["allowed_regions"]) };
}
export function validateResidency(d: ResidencyDraft): Errors {
  return {
    ...checkSelection("geographies", d.geographies, GEOGRAPHIES, 0, LIMITS.residency.geographies),
    ...checkTokenList("regions", d.regions, {
      max: LIMITS.residency.regions,
      pattern: TOKEN,
      maxLength: 128,
    }),
  };
}
export function residencyParams(d: ResidencyDraft): Record<string, unknown> {
  return { allowed_geographies: [...d.geographies], allowed_regions: trimAll(d.regions) };
}

// budget
export const budgetDefaults = (): BudgetDraft => ({
  budget_record_id: "",
  threshold_percent: "80",
  on_breach: "alert",
});
export function budgetFrom(params: unknown): BudgetDraft {
  const o = obj(params);
  return {
    budget_record_id: str(o["budget_record_id"]),
    threshold_percent: numText(o["threshold_percent"]),
    on_breach: str(o["on_breach"]) || "alert",
  };
}
export function validateBudget(d: BudgetDraft): Errors {
  const out: Record<string, string> = {};
  const id = d.budget_record_id.trim();
  if (id === "") out["budget_record_id"] = V.required;
  else if (!RECORD_ID.test(id)) out["budget_record_id"] = V.pattern;
  const t = LIMITS.budget.thresholdPercent;
  const threshold = checkInteger(d.threshold_percent, t.min, t.max);
  if (threshold !== undefined) out["threshold_percent"] = threshold;
  if (!(ON_BREACH as readonly string[]).includes(d.on_breach)) out["on_breach"] = V.required;
  return out;
}
export function budgetParams(d: BudgetDraft): Record<string, unknown> {
  return {
    budget_record_id: d.budget_record_id.trim(),
    threshold_percent: Number(d.threshold_percent.trim()),
    on_breach: d.on_breach,
  };
}

// required_owner
export const requiredOwnerDefaults = (): RequiredOwnerDraft => ({
  min_owners: SCHEMA_DEFAULTS.minOwners,
  require_active_owner: SCHEMA_DEFAULTS.requireActiveOwner,
});
export function requiredOwnerFrom(params: unknown): RequiredOwnerDraft {
  const o = obj(params);
  return {
    min_owners: numText(o["min_owners"]),
    require_active_owner: bool(o["require_active_owner"], SCHEMA_DEFAULTS.requireActiveOwner),
  };
}
export function validateRequiredOwner(d: RequiredOwnerDraft): Errors {
  const b = LIMITS.requiredOwner.minOwners;
  const error = checkInteger(d.min_owners, b.min, b.max, true);
  return error === undefined ? {} : { min_owners: error };
}
export function requiredOwnerParams(d: RequiredOwnerDraft): Record<string, unknown> {
  const out: Record<string, unknown> = { require_active_owner: d.require_active_owner };
  if (d.min_owners.trim() !== "") out["min_owners"] = Number(d.min_owners.trim());
  return out;
}

// required_attestation
export const requiredAttestationDefaults = (): RequiredAttestationDraft => ({
  attestation_kind: "owner_recertification",
  max_age_days: "90",
});
export function requiredAttestationFrom(params: unknown): RequiredAttestationDraft {
  const o = obj(params);
  return {
    attestation_kind: str(o["attestation_kind"]) || "owner_recertification",
    max_age_days: numText(o["max_age_days"]),
  };
}
export function validateRequiredAttestation(d: RequiredAttestationDraft): Errors {
  const out: Record<string, string> = {};
  if (!(ATTESTATION_KINDS as readonly string[]).includes(d.attestation_kind)) {
    out["attestation_kind"] = V.required;
  }
  const b = LIMITS.requiredAttestation.maxAgeDays;
  const error = checkInteger(d.max_age_days, b.min, b.max);
  if (error !== undefined) out["max_age_days"] = error;
  return out;
}
export function requiredAttestationParams(d: RequiredAttestationDraft): Record<string, unknown> {
  return { attestation_kind: d.attestation_kind, max_age_days: Number(d.max_age_days.trim()) };
}

// required_approval
export const requiredApprovalDefaults = (): RequiredApprovalDraft => ({
  entity_types: [...SCHEMA_DEFAULTS.entityTypes],
  block_activation: SCHEMA_DEFAULTS.blockActivation,
});
export function requiredApprovalFrom(params: unknown): RequiredApprovalDraft {
  const o = obj(params);
  return {
    entity_types: Array.isArray(o["entity_types"])
      ? texts(o["entity_types"])
      : [...SCHEMA_DEFAULTS.entityTypes],
    block_activation: bool(o["block_activation"], SCHEMA_DEFAULTS.blockActivation),
  };
}
export function validateRequiredApproval(d: RequiredApprovalDraft): Errors {
  const b = LIMITS.requiredApproval.entityTypes;
  return checkTokenList("entity_types", d.entity_types, {
    min: b.min,
    max: b.max,
    pattern: ENTITY_TYPE,
    maxLength: 64,
  });
}
export function requiredApprovalParams(d: RequiredApprovalDraft): Record<string, unknown> {
  return { entity_types: trimAll(d.entity_types), block_activation: d.block_activation };
}

// content_rule
export const contentRuleDefaults = (): ContentRuleDraft => ({
  detected_categories: [],
  min_count: SCHEMA_DEFAULTS.minCount,
  parts: [],
  window_minutes: SCHEMA_DEFAULTS.windowMinutes,
});
export function contentRuleFrom(params: unknown): ContentRuleDraft {
  const o = obj(params);
  return {
    detected_categories: texts(o["detected_categories"]),
    min_count: numText(o["min_count"]),
    parts: texts(o["parts"]),
    window_minutes: numText(o["window_minutes"]),
  };
}
export function validateContentRule(d: ContentRuleDraft): Errors {
  const L = LIMITS.contentRule;
  const out: Record<string, string> = {
    ...checkSelection(
      "detected_categories",
      d.detected_categories,
      DETECTED_CATEGORIES,
      L.categories.min,
      L.categories.max,
    ),
    ...checkSelection("parts", d.parts, CONTENT_PARTS, 0, L.parts),
  };
  const count = checkInteger(d.min_count, L.minCount.min, L.minCount.max, true);
  if (count !== undefined) out["min_count"] = count;
  const window = checkInteger(d.window_minutes, L.windowMinutes.min, L.windowMinutes.max, true);
  if (window !== undefined) out["window_minutes"] = window;
  return out;
}
export function contentRuleParams(d: ContentRuleDraft): Record<string, unknown> {
  const out: Record<string, unknown> = {
    detected_categories: [...d.detected_categories],
    parts: [...d.parts],
  };
  if (d.min_count.trim() !== "") out["min_count"] = Number(d.min_count.trim());
  if (d.window_minutes.trim() !== "") out["window_minutes"] = Number(d.window_minutes.trim());
  return out;
}

// registration_required
export const registrationDefaults = (): RegistrationDraft => ({
  entity_types: ["agent"],
  grace_period_hours: SCHEMA_DEFAULTS.graceHours,
});
export function registrationFrom(params: unknown): RegistrationDraft {
  const o = obj(params);
  return {
    entity_types: texts(o["entity_types"]),
    grace_period_hours: numText(o["grace_period_hours"]),
  };
}
export function validateRegistration(d: RegistrationDraft): Errors {
  const L = LIMITS.registration;
  const out: Record<string, string> = {
    ...checkSelection(
      "entity_types",
      d.entity_types,
      REGISTRATION_ENTITY_TYPES,
      L.entityTypes.min,
      L.entityTypes.max,
    ),
  };
  const grace = checkInteger(d.grace_period_hours, L.graceHours.min, L.graceHours.max, true);
  if (grace !== undefined) out["grace_period_hours"] = grace;
  return out;
}
export function registrationParams(d: RegistrationDraft): Record<string, unknown> {
  const out: Record<string, unknown> = { entity_types: [...d.entity_types] };
  if (d.grace_period_hours.trim() !== "") {
    out["grace_period_hours"] = Number(d.grace_period_hours.trim());
  }
  return out;
}

// -- Rule and policy ---------------------------------------------------------------------------------

export interface PolicyFieldsDraft {
  readonly policy_id: string;
  readonly display_name: string;
  readonly document_url: string;
  readonly mode: string;
  readonly severity: string;
}

export function validatePolicyFields(draft: PolicyFieldsDraft, isNew: boolean): Errors {
  const out: Record<string, string> = {};
  if (isNew && !SLUG.test(draft.policy_id.trim())) out["policy_id"] = V.slug;
  const name = draft.display_name.trim();
  if (name.length < 1 || name.length > LIMITS.displayName.max) out["display_name"] = V.nameLength;
  const url = draft.document_url.trim();
  if (url !== "" && (url.length > LIMITS.documentUrl.max || !HTTPS_URL.test(url))) {
    out["document_url"] = V.httpsUrl;
  }
  if (!(SEVERITIES as readonly string[]).includes(draft.severity)) out["severity"] = V.required;
  if (!(MODES as readonly string[]).includes(draft.mode)) out["mode"] = V.required;
  return out;
}

export function validateRuleHeader(
  ruleId: string,
  severity: string,
  allRuleIds: readonly string[],
): Errors {
  const out: Record<string, string> = {};
  const id = ruleId.trim();
  if (!SLUG.test(id)) out["rule_id"] = V.slug;
  else if (allRuleIds.filter((other) => other.trim() === id).length > 1) {
    out["rule_id"] = V.duplicateRuleId;
  }
  if (severity !== "" && !(SEVERITIES as readonly string[]).includes(severity)) {
    out["severity"] = V.required;
  }
  return out;
}
