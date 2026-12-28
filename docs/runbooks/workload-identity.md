# Workload identity and secrets on AWS, Google Cloud and Kubernetes

This page is for the operator of an installation with `NS_PLATFORM` set to `aws`, `gcp` or
`kubernetes`. It says how the API and the workers prove who they are, where they read secrets, and
which settings limit both. Azure installations use managed identity and Key Vault as before; none of
these settings applies there.

Nothing here has run against AWS, Google Cloud or a real cluster. Vault KV and transit ran against
OpenBao 2.7.3 in a container. The rest ran on recorded answers. The last section lists what is open.

## Two rules

A setting holds a name, an address or an allowlist, never a secret. Outside `NS_ENV=local` the
process refuses to build a store, a broker client or a reader when a portable setting contains a
password, a key or a connection string (`static_credential_refused`, with the name of the setting).

Only the identity you configure is used. The process does not look at `AWS_ACCESS_KEY_ID`,
`AWS_ROLE_ARN`, AWS profiles, instance metadata, `GOOGLE_APPLICATION_CREDENTIALS` or application
default credentials. If the configured identity fails, the call fails.

## Identity settings

Set the same values on the API and the workers.

| Variable | Used on | Meaning |
|---|---|---|
| `NS_WORKLOAD_IDENTITY` | all | `eks` on `aws`, `gke` on `gcp`, `kubernetes` on `kubernetes`, or `none` (the default) |
| `NS_WORKLOAD_IDENTITY_SUBJECT` | `eks`, `gke` | the IAM role ARN, or the Google service-account email |
| `NS_WORKLOAD_IDENTITY_ISSUER` | `eks`, `kubernetes`, and wherever Vault is used | the exact issuer of the cluster's service-account tokens |
| `NS_SECRETS_AWS_REGION` | `eks` | the region of STS, Secrets Manager, KMS, RDS and MSK |

To read the issuer of a cluster:

```bash
kubectl get --raw /.well-known/openid-configuration
```

### EKS

Annotate the service account with the role (IAM roles for service accounts). The EKS webhook then
mounts a token at `/var/run/secrets/eks.amazonaws.com/serviceaccount/token`, and that path is the
only one read. The process checks audience `sts.amazonaws.com`, issuer and expiry, exchanges the
token at `sts.<region>.amazonaws.com`, and refuses credentials that belong to another role. EKS Pod
Identity is not supported.

### GKE

Turn on Workload Identity Federation for GKE and link the Kubernetes service account to a Google
service account. Before each token the process compares the email the metadata server reports with
`NS_WORKLOAD_IDENTITY_SUBJECT`. A node without the feature answers with the node's own account, and
that is refused. Access without a linked Google service account is not supported.

### Kubernetes

Mount a projected service-account token for each audience you need. The paths are fixed:

| Audience | Path | Used for |
|---|---|---|
| `vault` (or `NS_SECRETS_VAULT_AUDIENCE`) | `/var/run/secrets/neurosphere/vault/token` | signing in to Vault or OpenBao, on every platform |
| `kafka` | `/var/run/secrets/neurosphere/kafka/token` | signing in to Kafka with `NS_WORKLOAD_IDENTITY=kubernetes` |

A token with a second audience is refused, because the receiver could use it there.

## Where secrets are read

Each store has an allowlist. An unset allowlist allows nothing, and a reference outside it is
refused before anything is contacted.

| Store | Platforms | Reference kind | Allowlist |
|---|---|---|---|
| AWS Secrets Manager | `aws` | `aws_secrets_manager` | `NS_SECRETS_AWS_ACCOUNTS`, `NS_SECRETS_AWS_REGION` |
| Google Secret Manager | `gcp` | `gcp_secret_manager` | `NS_SECRETS_GCP_PROJECTS` |
| Kubernetes Secret, mounted | all three | `kubernetes_secret` | `NS_SECRETS_K8S_MOUNT_ROOTS` |
| Vault or OpenBao, KV version 2 | all three | `vault_kv` | `NS_SECRETS_VAULT_ADDRESS`, `NS_SECRETS_VAULT_MOUNT`, `NS_SECRETS_VAULT_PATH_PREFIX` |

Lists are comma-separated. For Vault also set `NS_SECRETS_VAULT_ROLE`; `NS_SECRETS_VAULT_AUTH` can
only be `kubernetes`, and the auth method must be mounted at `auth/kubernetes`. The Vault mount
defaults to `secret`. Vault must be reached over HTTPS, and a standby that answers with a redirect
counts as a failure, so point the address at a load balancer that finds the active node.

Mount each Kubernetes Secret at `<mount root>/<secret name>`, for example
`/mnt/neurosphere/producer`. Do not use `subPath`: Kubernetes never updates such a mount. A link
that leaves the directory of its own Secret is refused. The value is the file's exact text, so a
trailing newline is part of it.

A secret must be text of at most 64 KiB. Binary secrets in AWS Secrets Manager are refused.

## Naming a secret in a setting

Some settings name a secret by text:

| Store | Text |
|---|---|
| AWS Secrets Manager | `arn:aws:secretsmanager:<region>:<account>:secret:<name>-<suffix>` |
| Google Secret Manager | `projects/<project id>/secrets/<name>/versions/<number or latest>` |
| Kubernetes Secret | `kubernetes:<secret name>/<key>` |
| Vault or OpenBao | `vault:<mount>#<path>#<key>` |

| Variable | Secret | When it is read |
|---|---|---|
| `NS_AUTH_PSEUDONYM_KEY_REFERENCE` | the principal pseudonym key, at least 32 bytes, the same on the API and the workers | once, at start |
| `NS_SECRETS_POSTGRES_PASSWORD_REFERENCE` | the database password, where IAM sign-in is not used | for new connections, at most 60 seconds old |
| `NS_SECRETS_MODEL_TOKEN_REFERENCE` | the bearer token of an `openai_compatible` model endpoint | per call, at most 60 seconds old |
| `NS_SECRETS_DATABRICKS_TOKEN_REFERENCE` | a Databricks token for analytics | per call, at most 60 seconds old |
| `NS_SECRETS_S3_KEY_ID_REFERENCE`, `NS_SECRETS_S3_SECRET_KEY_REFERENCE` | the key pair of an S3-compatible store without cloud identity | again after about 5 minutes |

Off Azure `NS_AUTH_PSEUDONYM_KEY` is refused outside local. The application reads the key itself and
does not start sign-in without it. Never rotate this key in place: a new key gives every person and
service a new id (`docs/runbooks/identity-oidc.md`).

Connector and notification credentials are chosen in the administration pages, which offer the kinds
the platform can read. A worker role reads its connector secret when the role starts.

## Rotation

Create the new version and wait for the times in the table above. No restart is needed for the
database, model, Databricks and S3 secrets. A Kubernetes Secret also needs the kubelet's sync
before the file changes. When a read fails after the old value has reached its age, the call fails;
the old value is not used longer.

IAM database tokens and Kafka tokens last 15 minutes on AWS, Google access tokens up to an hour.
They are replaced five minutes before they expire.

## What signs in with what

| Client | `aws` | `gcp` | `kubernetes` |
|---|---|---|---|
| PostgreSQL (`NS_POSTGRES_AUTH=token`) | RDS IAM token | Cloud SQL IAM token over TLS, no proxy | referenced password |
| Kafka (SASL OAUTHBEARER) | MSK IAM | Google Managed Kafka | projected service-account token |
| Buckets | role credentials | service-account token | referenced key pair |
| Bedrock, Vertex | role credentials | service-account token | not offered |
| `openai_compatible` model | referenced token | referenced token | referenced token |
| Interaction content key | AWS KMS | Cloud KMS | Vault transit |

Tokens go only to hosts of the provider. `NS_POSTGRES_HOST` must be the RDS endpoint in the
configured region (AWS does not accept a custom DNS name here), and `NS_KAFKA_BOOTSTRAP_SERVERS`
must end in `.kafka.<region>.amazonaws.com`, `.kafka-serverless.<region>.amazonaws.com` or
`.managedkafka.<project>.cloud.goog`.

On Kubernetes the broker has to trust the cluster's issuer: configure its OAUTHBEARER listener with
the cluster's JWKS, issuer and audience `kafka`. There is no setting for a SASL password or a client
certificate. A private certificate authority goes in the standard `SSL_CERT_FILE` variable.

## Interaction content

Capture of prompt and response content stays off on all three platforms, with reason
`capture_key_wrap_unavailable`. Key wrapping with AWS KMS, Cloud KMS and Vault transit is built and
tested (`NS_SECRETS_KEY_WRAP_KEY` names the key), but the stored capture setting can name only a Key
Vault key and an Azure storage account, and there is no content store on S3 or Google Cloud Storage.

## Reason codes

| Reason | Meaning | What to do |
|---|---|---|
| `cloudauth_config` | a setting is missing or malformed | read the setting named in the log |
| `static_credential_refused` | a secret value is in a setting | move it to a secret store and name it by reference |
| `workload_identity_unconfigured` | the client needs an identity and none is configured | set `NS_WORKLOAD_IDENTITY` and its subject |
| `workload_identity_unavailable` | the token was missing, for someone else or refused, or the provider did not answer | check the service-account annotation, the issuer and the role's trust policy |
| `credential_reference_invalid` | the platform cannot read this kind, or it is outside the allowlist | compare the reference with the allowlists |
| `credential_unavailable` | the store refused or failed | check the permission on that one secret |
| `pseudonym_key_unavailable` | the pseudonym key could not be read | as above, for `NS_AUTH_PSEUDONYM_KEY_REFERENCE` |
| `model_credential_unconfigured`, `databricks_credential_unconfigured` | the matching reference is not set | set it |

Messages and logs never name the secret, the account, the path or the key.

## Permissions

| Platform | Grant |
|---|---|
| `aws` | `secretsmanager:GetSecretValue` on the named secrets, `rds-db:connect` for the database user, `kafka-cluster:Connect` and the topic actions, the bucket actions, `kms:Encrypt` and `kms:Decrypt` on the content key |
| `gcp` | Secret Accessor on the named secrets, Cloud SQL Client and Instance User, Managed Kafka Client, the bucket role, Cloud KMS Encrypter/Decrypter on the content key |
| Vault | a role bound to this service account and audience, with `read` on `<mount>/data/<prefix>/*` and `update` on the two transit paths |

On AWS block the pods' access to the node's instance profile as well. The application does not use
it, but other code in the pod could.

## What was checked

Read on 2026-12-28 unless a date is given.

| Fact | Source | State |
|---|---|---|
| Role exchange, session length, response fields | <https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRoleWithWebIdentity.html> | recorded answer |
| Token path on EKS | <https://docs.aws.amazon.com/eks/latest/userguide/pod-configuration.html> | documented |
| `GetSecretValue` | <https://docs.aws.amazon.com/secretsmanager/latest/apireference/API_GetSecretValue.html> | recorded answer |
| RDS token: 15 minutes, TLS, no custom DNS name | <https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.IAMDBAuth.html> | equal to the token botocore 1.45.6 makes |
| MSK IAM for Python clients over OAUTHBEARER | <https://docs.aws.amazon.com/msk/latest/developerguide/iam-access-control.html> and AWS's signer <https://github.com/aws/aws-msk-iam-sasl-signer-python> | same token shape; supported by `aiokafka` 0.15.0 |
| MSK broker names | <https://docs.aws.amazon.com/msk/latest/developerguide/get-bootstrap-cli.html> | documented; the serverless name is UNVERIFIED |
| Metadata token request and answer | <https://docs.cloud.google.com/compute/docs/access/authenticate-workloads> | recorded answer |
| `scopes` parameter of that request | `google-auth` 2.63.7 source; the documentation does not list it | UNVERIFIED |
| `sqlservice.login` scope | Google's Cloud SQL connector source; the documentation says only "Cloud SQL Admin API scope" | UNVERIFIED |
| Cloud SQL IAM sign-in without the proxy, token as password over TLS | <https://docs.cloud.google.com/sql/docs/postgres/iam-authentication> | documented |
| Managed Kafka OAUTHBEARER | <https://docs.cloud.google.com/managed-service-for-apache-kafka/docs/authentication-kafka>, token shape from <https://github.com/googleapis/managedkafka> | same token shape |
| Managed Kafka bootstrap names | <https://docs.cloud.google.com/managed-service-for-apache-kafka/docs/view-cluster> says the format may differ | UNVERIFIED; another name is refused |
| Secret Manager `access` | <https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets.versions/access> | recorded answer |
| Cloud KMS `encrypt` and `decrypt` | <https://docs.cloud.google.com/kms/docs/reference/rest/v1/projects.locations.keyRings.cryptoKeys/encrypt> | recorded answer; status 400 for a refused ciphertext is UNVERIFIED |
| AWS KMS `Encrypt` and `Decrypt` | <https://docs.aws.amazon.com/kms/latest/APIReference/API_Encrypt.html> | recorded answer |
| Kubernetes auth method of Vault | <https://developer.hashicorp.com/vault/api-docs/auth/kubernetes> | login shape run against OpenBao's `jwt` method; the Kubernetes method needs a cluster |
| KV version 2 and transit | <https://developer.hashicorp.com/vault/api-docs/secret/transit> | run against OpenBao 2.7.3 |
| Projected token refresh and audience | <https://kubernetes.io/docs/concepts/storage/projected-volumes/> | documented |
| Update of a mounted Secret | <https://kubernetes.io/docs/concepts/configuration/secret/> | the page did not load in full; the `..data` link layout and the delay are UNVERIFIED |

None of the three IAM mechanisms needed its fallback.

## Conformance

```bash
uv run pytest -q tests/conformance/secret_readers
python scripts/portable/run_conformance.py --backend secrets
```

The first command runs every reader on recorded answers, with broken readers that must fail. The
second starts OpenBao, runs the Vault reader and the transit wrapper against it, and removes it.

## Open gates

Each needs an approved account and `NS_LIVE_APPROVED=1` (PRP-98): EKS and GKE workload identity,
AWS Secrets Manager, Google Secret Manager, RDS and Cloud SQL IAM sign-in, MSK and Managed Kafka,
S3, Google Cloud Storage, Bedrock and Vertex, AWS KMS and Cloud KMS, and a Vault or OpenBao server
with Kubernetes auth.
