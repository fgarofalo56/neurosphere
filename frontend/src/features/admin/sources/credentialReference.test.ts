import { describe, expect, it } from "vitest";
import {
  AZURE_KINDS,
  KIND_SPECS,
  credentialProblem,
  describeReference,
  fromReference,
  offeredKinds,
  toReference,
} from "./credentialReference";
import type { CredentialReference, CredentialReferenceKind } from "./types";

const GOOD: Readonly<Record<CredentialReferenceKind, readonly [string, CredentialReference]>> = {
  key_vault_secret: [
    "https://kv-e2e.vault.azure.net/secrets/gw-poll",
    {
      kind: "key_vault_secret",
      secret_uri: "https://kv-e2e.vault.azure.net/secrets/gw-poll",
    },
  ],
  managed_identity: [
    "11111111-1111-4111-8111-111111111111",
    {
      kind: "managed_identity",
      managed_identity_client_id: "11111111-1111-4111-8111-111111111111",
    },
  ],
  aws_secrets_manager: [
    "arn:aws:secretsmanager:eu-west-1:123456789012:secret:ns/producer-a1b2c3",
    {
      kind: "aws_secrets_manager",
      secret_arn: "arn:aws:secretsmanager:eu-west-1:123456789012:secret:ns/producer-a1b2c3",
    },
  ],
  gcp_secret_manager: [
    "projects/acme-prod-1/secrets/producer/versions/latest",
    {
      kind: "gcp_secret_manager",
      secret_version_name: "projects/acme-prod-1/secrets/producer/versions/latest",
    },
  ],
  kubernetes_secret: [
    "producer/api-key",
    {
      kind: "kubernetes_secret",
      kubernetes_secret_name: "producer",
      kubernetes_secret_key: "api-key",
    },
  ],
  vault_kv: [
    "secret#neurosphere/producer#api-key",
    {
      kind: "vault_kv",
      vault_mount: "secret",
      vault_path: "neurosphere/producer",
      vault_key: "api-key",
    },
  ],
};
const KINDS = Object.keys(KIND_SPECS) as CredentialReferenceKind[];

// Built from parts, so that no secret scanner reads a fixture as a credential.
const VALUES: readonly string[] = [
  ["-----BEGIN", "PRIVATE KEY-----"].join(" "),
  "AKIA" + "A".repeat(16),
  ["eyJhbGciOi", "eyJzdWIiOi", "c2ln"].join("."),
  "ghp_" + "a".repeat(30),
  "hvs." + "a".repeat(30),
  "Endpoint=sb://x;SharedAccess" + "Key=abc",
  "postgres://user:" + "pass@db.test/ns",
];

describe("credential references", () => {
  it.each(KINDS)("%s survives the round trip", (kind) => {
    const [text, reference] = GOOD[kind];
    expect(credentialProblem({ kind, value: ` ${text} ` })).toBeUndefined();
    expect(toReference({ kind, value: ` ${text} ` })).toEqual(reference);
    expect(fromReference(reference)).toEqual({ kind, value: text });
    expect(describeReference(reference)).toBe(`${KIND_SPECS[kind].short}: ${text}`);
  });

  it.each(KINDS)("%s never accepts a value", (kind) => {
    for (const value of VALUES) {
      expect(credentialProblem({ kind, value })).toContain("never accepted");
    }
  });

  it("only a managed identity may be empty: the system-assigned one", () => {
    for (const kind of KINDS.filter((k) => k !== "managed_identity")) {
      expect(credentialProblem({ kind, value: "" })).toContain("never accepted");
    }
    expect(credentialProblem({ kind: "managed_identity", value: "" })).toBeUndefined();
    expect(toReference({ kind: "managed_identity", value: " " })).toEqual({
      kind: "managed_identity",
    });
    expect(describeReference({ kind: "managed_identity" })).toBe(
      "Managed identity: system-assigned",
    );
  });

  it.each(KINDS)("%s refuses the reference of another kind", (kind) => {
    for (const other of KINDS.filter((k) => k !== kind)) {
      expect(credentialProblem({ kind, value: GOOD[other][0] })).toBeDefined();
    }
  });

  it.each([
    ["aws_secrets_manager", GOOD.aws_secrets_manager[0].replace("arn:aws:", "arn:aws-us-gov:")],
    ["gcp_secret_manager", "projects/acme-prod-1/secrets/producer"],
    ["kubernetes_secret", "producer/.."],
    ["kubernetes_secret", "producer/a/b"],
    ["vault_kv", "secret#../sys#key"],
    ["vault_kv", "secret#a b#key"],
  ] as const)("%s refuses %s", (kind, value) => {
    expect(credentialProblem({ kind, value })).toBeDefined();
  });

  it("offers what the deployment reports", () => {
    expect(offeredKinds(undefined)).toEqual(AZURE_KINDS);
    expect(offeredKinds([])).toEqual(AZURE_KINDS);
    expect(offeredKinds(["managed_identity", "key_vault_secret"])).toEqual(AZURE_KINDS);
    expect(offeredKinds(["vault_kv", "aws_secrets_manager", "from_the_future"])).toEqual([
      "aws_secrets_manager",
      "vault_kv",
    ]);
  });

  it("describes none", () => {
    expect(toReference({ kind: "none", value: "x" })).toBeNull();
    expect(describeReference(null)).toBe("None");
    expect(credentialProblem({ kind: "none", value: "" })).toBeUndefined();
  });
});
