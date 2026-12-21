"""Valid PRP-86 credential references (identifiers only; the account id is the AWS doc example).

Self-contained (no import from another test package) so the directory cannot shadow or be
shadowed by a same-named helper elsewhere in one pytest session.
"""

from __future__ import annotations

ACCOUNT = "1234" * 3

NEW_REFERENCES: dict[str, dict[str, str]] = {
    "aws_secrets_manager": {
        "kind": "aws_secrets_manager",
        "secret_arn": f"arn:aws:secretsmanager:us-west-2:{ACCOUNT}:secret:prod/db/reader-a1b2c3",
    },
    "gcp_secret_manager": {
        "kind": "gcp_secret_manager",
        "secret_version_name": "projects/contoso-prod-01/secrets/gateway-poll/versions/latest",
    },
    "kubernetes_secret": {
        "kind": "kubernetes_secret",
        "kubernetes_secret_name": "ns-connector-github",
        "kubernetes_secret_key": "api-token",
    },
    "vault_kv": {
        "kind": "vault_kv",
        "vault_mount": "secret",
        "vault_path": "neurosphere/connectors/github",
        "vault_key": "username",
    },
    "workload_identity": {
        "kind": "workload_identity",
        "workload_identity_subject": f"arn:aws:iam::{ACCOUNT}:role/neurosphere-reader",
    },
}
#: The kinds that hold a secret (a notification channel endpoint needs one of these).
SECRET_STORE_KINDS = ("aws_secrets_manager", "gcp_secret_manager", "kubernetes_secret", "vault_kv")


def credential_shaped() -> list[str]:
    """Known credential formats, built at run time so no literal looks like a credential."""
    return [
        "gh" + "p_" + "A1b2" * 6,
        "s" + "k-" + "Z9y8" * 6,
        "AK" + "IA" + "ABCD" * 4,
        "ey" + "J" + "abcdef." + "ghijkl." + "mnop",
    ]
