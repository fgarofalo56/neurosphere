/**
 * PRP-142 item 10: a policy rule as one plain sentence. Pure and deterministic: fixed templates
 * over the rule's own fields, no model call. A rule kind without a template (or a rule with no
 * usable fields) falls back to the policy's name and description, so the page never shows a
 * blank. Canonical ids (deployment ids, budget record ids) are never written into a sentence;
 * they are counted instead, so the sentence stays readable and the id stays in its own slot.
 */

/** The part of a rule the sentence needs. `PolicyRule` satisfies it. */
export interface SentenceRule {
  readonly kind: string;
  readonly params?: unknown;
}

/** The policy's own words, used when a rule kind has no template. */
export interface SentenceFallback {
  readonly name?: string | null | undefined;
  readonly description?: string | null | undefined;
}

/** Rule kinds that have a sentence template. Every other kind uses the fallback. */
export const SENTENCE_RULE_KINDS: readonly string[] = [
  "model_allow_list",
  "data_sensitivity_access",
  "residency",
  "budget",
  "required_owner",
  "required_attestation",
  "required_approval",
  "content_rule",
  "registration_required",
];

function obj(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function texts(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((v): v is string => typeof v === "string")
    .map((v) => v.trim())
    .filter((v) => v !== "");
}

function whole(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

/** "a", "a and b", "a, b and c". */
export function joinWords(items: readonly string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items.at(-1) ?? ""}`;
}

/** `read_or_write` becomes `read or write`; a wire word is shown as words, never as an enum. */
function words(value: string): string {
  return value.replace(/[_-]+/g, " ").trim();
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

function modelAllowList(params: Record<string, unknown>): string | undefined {
  const models = Array.isArray(params["allowed_models"]) ? params["allowed_models"] : [];
  const named = models
    .map((m) => {
      const o = obj(m);
      const name = typeof o["model_name"] === "string" ? o["model_name"].trim() : "";
      const version = typeof o["model_version"] === "string" ? o["model_version"].trim() : "";
      return name === "" ? "" : version === "" ? name : `${name} (${version})`;
    })
    .filter((n) => n !== "");
  const deployments = texts(params["allowed_deployment_ids"]).length;
  if (named.length === 0 && deployments === 0) {
    return "Agents may use only approved models, and none are listed yet.";
  }
  const extra =
    deployments === 0
      ? ""
      : ` or ${plural(deployments, "approved deployment", "approved deployments")}`;
  if (named.length === 0) {
    return `Agents may use only ${plural(deployments, "approved deployment", "approved deployments")}.`;
  }
  return `Agents may use only ${joinWords(named)}${extra}.`;
}

const ALLOWED_WHEN: Readonly<Record<string, string>> = {
  agent_version_approved: "the agent version is approved",
  exception_only: "an approved exception exists",
};

function dataSensitivity(params: Record<string, unknown>): string | undefined {
  const categories = texts(params["sensitivity_categories"]).map(words);
  const access = typeof params["access"] === "string" ? words(params["access"]) : "access";
  const whenRaw = typeof params["allowed_when"] === "string" ? params["allowed_when"] : "";
  const when = ALLOWED_WHEN[whenRaw] ?? (whenRaw === "" ? "approved" : words(whenRaw));
  const what = categories.length === 0 ? "sensitive data" : `${joinWords(categories)} data`;
  return `Agents may ${access} ${what} only when ${when}.`;
}

function residency(params: Record<string, unknown>): string | undefined {
  const geographies = texts(params["allowed_geographies"]).map(words);
  const regions = texts(params["allowed_regions"]);
  if (geographies.length === 0 && regions.length === 0) {
    return "Data must stay in approved locations, and none are listed yet.";
  }
  const parts: string[] = [];
  if (geographies.length > 0) parts.push(joinWords(geographies));
  if (regions.length > 0) parts.push(`${plural(regions.length, "named region", "named regions")}`);
  return `Data must stay in ${parts.join(" and ")}.`;
}

function budget(params: Record<string, unknown>): string | undefined {
  const percent = whole(params["threshold_percent"]);
  const onBreach = typeof params["on_breach"] === "string" ? params["on_breach"] : "alert";
  const at = percent === undefined ? "its threshold" : `${percent}% of its budget`;
  if (onBreach === "alert") return `Raise an alert when spending reaches ${at}.`;
  if (onBreach === "propose_cap_change") {
    return `Propose a new spending cap when spending reaches ${at}.`;
  }
  return `Act (${words(onBreach)}) when spending reaches ${at}.`;
}

function requiredOwner(params: Record<string, unknown>): string | undefined {
  const min = whole(params["min_owners"]) ?? 1;
  const active = params["require_active_owner"] !== false;
  if (min <= 0) return "Owners are not required.";
  const owners = plural(min, "owner", "owners");
  return active
    ? `Everything needs at least ${owners}, and the owner must be active.`
    : `Everything needs at least ${owners}.`;
}

function requiredAttestation(params: Record<string, unknown>): string | undefined {
  const days = whole(params["max_age_days"]);
  const kindRaw = typeof params["attestation_kind"] === "string" ? params["attestation_kind"] : "";
  const kind = words(kindRaw);
  const subject = kind === "" ? "An attestation" : `${/^[aeiou]/i.test(kind) ? "An" : "A"} ${kind}`;
  return days === undefined
    ? `${subject} is required and must stay current.`
    : `${subject} is required at least every ${plural(days, "day", "days")}.`;
}

function requiredApproval(params: Record<string, unknown>): string | undefined {
  const types = texts(params["entity_types"]).map(words);
  const what = types.length === 0 ? "Changes" : `Changes to ${joinWords(types)}`;
  return params["block_activation"] === false
    ? `${what} need an approval, but are not blocked while they wait.`
    : `${what} need an approval before they can be activated.`;
}

function contentRule(params: Record<string, unknown>): string | undefined {
  const categories = texts(params["detected_categories"]).map(words);
  const count = whole(params["min_count"]) ?? 1;
  const window = whole(params["window_minutes"]);
  const parts = texts(params["parts"]).map(words);
  const what = categories.length === 0 ? "sensitive content" : joinWords(categories);
  const where = parts.length === 0 ? "" : ` in ${joinWords(parts)}`;
  const within = window === undefined ? "" : ` within ${plural(window, "minute", "minutes")}`;
  const found =
    count <= 1
      ? `Flag any ${what} found${where}`
      : `Flag ${what} found ${count} or more times${where}`;
  return `${found}${within}.`;
}

function registrationRequired(params: Record<string, unknown>): string | undefined {
  const types = texts(params["entity_types"]).map(words);
  const grace = whole(params["grace_period_hours"]);
  const what = types.length === 0 ? "New entries" : `New ${joinWords(types)} entries`;
  if (grace === undefined || grace <= 0) return `${what} must be registered straight away.`;
  return `${what} must be registered within ${plural(grace, "hour", "hours")}.`;
}

const TEMPLATES: Readonly<Record<string, (params: Record<string, unknown>) => string | undefined>> =
  {
    model_allow_list: modelAllowList,
    data_sensitivity_access: dataSensitivity,
    residency,
    budget,
    required_owner: requiredOwner,
    required_attestation: requiredAttestation,
    required_approval: requiredApproval,
    content_rule: contentRule,
    registration_required: registrationRequired,
  };

/** The fallback sentence: the policy name and description, or a plain statement when both are empty. */
export function fallbackSentence(fallback: SentenceFallback | undefined): string {
  const name = fallback?.name?.trim() ?? "";
  const description = fallback?.description?.trim() ?? "";
  if (name !== "" && description !== "") {
    const stop = /[.!?]$/.test(description) ? "" : ".";
    return `${name}: ${description}${stop}`;
  }
  if (name !== "") return `${name}.`;
  if (description !== "") return /[.!?]$/.test(description) ? description : `${description}.`;
  return "This policy has no written summary.";
}

/**
 * One plain sentence for a rule. A kind that has no template, or an input that is not an object,
 * returns the fallback built from the policy name and description.
 */
export function policySentence(rule: SentenceRule, fallback?: SentenceFallback): string {
  const template = Object.prototype.hasOwnProperty.call(TEMPLATES, rule.kind)
    ? TEMPLATES[rule.kind]
    : undefined;
  if (template === undefined) return fallbackSentence(fallback);
  return template(obj(rule.params)) ?? fallbackSentence(fallback);
}

/** The sentence a policy list row shows: its first rule, plus how many more rules follow. */
export function policyHeadline(
  rules: readonly SentenceRule[] | undefined | null,
  fallback?: SentenceFallback,
): string {
  const list = Array.isArray(rules) ? rules : [];
  const first = list[0];
  if (first === undefined) return fallbackSentence(fallback);
  const sentence = policySentence(first, fallback);
  const more = list.length - 1;
  return more <= 0
    ? sentence
    : `${sentence} ${plural(more, "more rule follows", "more rules follow")}.`;
}
