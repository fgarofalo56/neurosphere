# Portable streaming and object storage

## Verification record

PRP-92 item 1, run on 2026-12-27 on Windows 11 with Docker 29.10.1, against the compose fragments in `infra/compose/portable/`. Clients: `aiokafka` 0.15.0, `boto3` 1.45.0 with `botocore` 1.45.6, `google-cloud-storage` 3.18.2. The probe scripts were throwaway and are not committed; the conformance suites of items 4 and 5 are the repeatable form of these checks.

Every result below is about the local container. No Amazon MSK, Google Cloud Managed Service for Apache Kafka, Strimzi, Amazon S3 or Google Cloud Storage service was contacted.

### Kafka

| Check | How it was run | Outcome | What it changes for this PRP |
|---|---|---|---|
| Single-node KRaft broker starts healthy and is reachable from the host | `up -d --wait`, then clients on `127.0.0.1:29092` | Verified | Native-image fallback not needed. The data directory needs a tmpfs owned by uid 1000 |
| Idempotent production with `acks=all`, keyed send | 40 records over 5 keys and 4 partitions | Verified: each key stayed on one partition and in order | `confluent-kafka` fallback not needed |
| Group join and manual commit of `last_offset + 1` | Read 40, commit, stop, send 7 more, start a second consumer in the same group | Verified: it received exactly the 7 new records | None |
| New group starts at the earliest offset | `auto_offset_reset="earliest"`, new group id | Verified: 47 of 47 records from offset 0 | None |
| Two members split a topic and one leaves | 4 partitions, 2 consumers | Verified: 2 partitions each after 0.5 s; the survivor held all 4 after 0.6 s | None |
| Handler outlives `max_poll_interval_ms`, another member remains | `max_poll_interval_ms=2000`, handler idle 8 s | Verified: the other member took both partitions after 2.5 s and received the 5 uncommitted records; the late commit raised `CommitFailedError` | The consumer must catch `CommitFailedError` and carry on |
| The same, with only one member in the group | `max_poll_interval_ms=1500`, handler idle 4 s | The late commit was accepted without an error | A test for `CommitFailedError` needs a second member |
| Commit for a partition this member does not own | `commit({partition: offset})` after a split | `IllegalStateError`, raised by the client | Filter offsets by `assignment()` before a commit, or catch it |
| Oversize record | 2,000,000 bytes, with the default `max_request_size` (1,048,576) and with 5,000,000 | `MessageSizeTooLargeError` both times; the producer stayed usable | One mapping to `PayloadTooLargeError` covers the client and broker limits |
| Unreachable broker | Producer start against a closed port | `KafkaConnectionError` | Maps to `DependencyTransientError` |
| Authorization failures | Source only | OPEN: the local broker has no authorization | Map `TopicAuthorizationFailedError`, `GroupAuthorizationFailedError` and `ClusterAuthorizationFailedError` to `ForbiddenError` |
| `getmany`, `seek`, `commit(offsets)`, `committed`, rebalance listener | Installed source; `getmany`, `seek`, `commit` and the listener also exercised against the broker | `AIOKafkaConsumer` has all of them (`committed` was read in the source only); `seek` is synchronous; `subscribe(listener=ConsumerRebalanceListener)` calls `on_partitions_revoked` and `on_partitions_assigned` | None |
| SASL OAUTHBEARER token provider hook (MSK IAM, Google Managed Kafka) | Source only: `aiokafka.abc.AbstractTokenProvider`, accepted as `sasl_oauth_token_provider` by the producer, consumer and admin client; `async token()`, optional `extensions()` | The hook exists. Live authentication is OPEN (PRP-98) | PRP-94 plugs its token providers in here. The source lists no `AWS_MSK_IAM` mechanism, so MSK IAM has to go through OAUTHBEARER |

### S3-compatible store

| Check | How it was run | Outcome | What it changes for this PRP |
|---|---|---|---|
| MinIO as the local store | Checked during planning on 2026-12-27: the `minio/minio` repository is archived and says it is no longer maintained; the Docker Hub tags `latest` and `RELEASE.2025-10-15T17-29-55Z` return 404 | Failed, fallback taken | SeaweedFS is the local store |
| `IfNoneMatch` in the installed `botocore` `PutObject` model | Service model inspection | Verified | No event hook needed |
| Second writer of `PutObject` with `If-None-Match: *` | One key, two writes | Verified: 412 `PreconditionFailed`, first bytes kept | 412 means "already exists" |
| 8 concurrent writers per key, small bodies (about 20 bytes) | 200 keys, 16 keys at a time | Verified: exactly 1 winner for 200 of 200 keys, 1,400 losers got 412, the stored bytes were the winner's | None |
| The same with 256 KiB bodies | 60 keys, 16 at a time | Verified: 1 winner for 60 of 60, 420 losers got 412 | None |
| The same with 5 MiB bodies | 56 keys, 4 at a time | Verified: 1 winner for 56 of 56, 392 losers got 412 | None |
| Time a losing writer waits | Same runs | Winners return in about 0.02 s; losers on a contended key return after up to 6.1 s, in steps of about 1 s. Unconditional puts to one key did not wait | Keep the read timeout well above 10 s, and race different keys in parallel in the suite |
| A key that is also a "directory" of other keys | Create `a/child`, then `a` | Failed: conditional create of `a` returns 412 while `get` and `head` of `a` return 404. The same 412 and 404 remain after `a/child` is deleted. An unconditional put of `a` succeeds | A 412 does not prove the object exists. Names must not be a path prefix of other names, or the adapter must confirm with `HeadObject` and raise |
| User metadata | `PutObject` with mixed-case keys, then `HeadObject` and `GetObject` | Verified: keys come back lower-case, values unchanged | None |
| Non-ASCII metadata value | Put `é` | `botocore` raises `ParamValidationError` before sending | Validate in the adapter and map it to the taxonomy |
| Metadata in `ListObjectsV2` | Entry keys inspected | None returned (`ETag`, `Key`, `LastModified`, `Size`, `StorageClass`) | Metadata listing needs `HeadObject` per object |
| Listing past 1,000 names | 1,105 flat and 1,105 nested names, default page and `MaxKeys=97` | Verified: no missing, duplicate or extra keys, byte order | None |
| Order where `/` competes with other characters | 16 names such as `a-c`, `a.b`, `a/b`, `a0`, page sizes 1, 2, 3, 5 and default | Verified: byte order | None |
| Delete and missing objects | Delete a missing key; get a missing key and bucket | Delete returns 204; get returns 404 `NoSuchKey` or `NoSuchBucket`; head returns code `404` | Tell a missing bucket apart from a missing object by the code |
| 5 MiB round trip and an 812-character key | Put and get | Verified | None |
| Conditional writes on Amazon S3 | Not run | OPEN (PRP-98) | None |

The fragment configures no S3 identities, so the store does not check credentials. The probes signed with the literal `local` as access key and secret key.

### Google Cloud Storage emulator

| Check | How it was run | Outcome | What it changes for this PRP |
|---|---|---|---|
| Client without `STORAGE_EMULATOR_HOST` | `Client(project="local", credentials=AnonymousCredentials(), client_options={"api_endpoint": "http://127.0.0.1:29443"})` | Verified for create, upload, download, list and delete | The adapter passes the endpoint explicitly |
| `if_generation_match=0`, second writer | One key, two writes | Verified: `PreconditionFailed` (412), first bytes kept | In-process fake not needed |
| 8 concurrent writers per key | 200 keys (about 20 bytes), 60 keys (256 KiB), 50 keys (5 MiB), multipart uploads | Verified: exactly 1 winner for every key, every loser got 412 | None |
| The same with resumable uploads | 50 keys of 600 KiB with `chunk_size=262144`; also a 9 MiB create and repeat | Verified: 1 winner for every key; the upload URL came back to `127.0.0.1:29443` | None |
| Metadata | Mixed-case keys and a non-ASCII value | Keys keep their case and non-ASCII is accepted, unlike S3 | The adapter must lower-case keys and refuse non-ASCII itself |
| Delete of a missing object | `blob.delete()` | Raises `NotFound` (404) | Swallow it to keep delete idempotent |
| Listing past 1,000 names | 1,105 flat and 1,105 nested names | Verified: byte order, nothing missing. The emulator returned all 1,105 in one page by default, and 12 pages with `page_size=97` | Force a small page size in the suite to exercise paging |
| A key that is also a prefix of other keys | Create `a/child` and `a` in both orders | Both exist and read back | None |
| Atomic create on the real service | Not run | OPEN (PRP-98) | None |

### SDK environment variables

| Check | How it was run | Outcome | What it changes for this PRP |
|---|---|---|---|
| `STORAGE_EMULATOR_HOST` | Set it, build a client with and without `api_endpoint` | An explicit `api_endpoint` wins, but the client still marks itself as using an emulator; without one the variable sets the endpoint | The adapter refuses the variable outside `local` instead of relying on precedence |
| `AWS_ENDPOINT_URL_S3` | Set it, build a client with and without `endpoint_url` | An explicit `endpoint_url` wins; without one the variable redirects the client | Outside `local`, decide explicitly whether to allow it |
| Ambient AWS profile | `boto3.client("s3")` with no explicit keys on a developer machine | `botocore` went to the user's profile and failed on its login provider | Tests and local runs pass explicit keys and point `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` at the null device |

## Images and licences

| Image | Tag | Digest | Licence | Licence source |
|---|---|---|---|---|
| `apache/kafka` | `4.4.0` | `sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f` | Apache-2.0 | `LICENSE` in the image; repository metadata |
| `chrislusf/seaweedfs` | `4.57` | `sha256:ac75168c58bd25cb9a01ae7e41647373c53a20894ed5696f3aa2d17f12a29e6f` | Apache-2.0 | Image label; repository metadata |
| `fsouza/fake-gcs-server` | `1.56.1` | `sha256:797ce226d62f947c009dc40246b30cfb456b8473d8241407f9d6f2c04e4d69ef` | BSD-2-Clause | Image label; repository metadata |

The images are local test fixtures. They are not shipped with the product and `scripts/licenses_report.py` does not scan them.
