"""Workload identity: what is sent where, for how long a token is used, and what never appears."""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from botocore.credentials import Credentials
from cloudauth_support import (  # pyright: ignore[reportMissingImports]
    ACCOUNT,
    CANARY,
    ISSUER,
    PROJECT,
    REGION,
    ROLE,
    SUBJECT,
    AwsRecorder,
    capture_everything,
    eks,
    error_text,
    gke,
    metadata_transport,
    no_chain,
    sts_answer,
    token_file,
)
from neurosphere_adapters_cloudauth.errors import WorkloadIdentityError
from neurosphere_adapters_cloudauth.tokens.aws import (
    aws_client,
    aws_endpoint,
    referenced_credentials,
)
from neurosphere_adapters_cloudauth.tokens.cache import MAX_ENTRIES, TokenCache
from neurosphere_adapters_cloudauth.tokens.google import GkeCredentials
from neurosphere_adapters_cloudauth.tokens.kafka import (
    ManagedKafkaToken,
    MskToken,
    ProjectedKafkaToken,
    check_brokers,
)
from neurosphere_adapters_cloudauth.tokens.metadata import CLOUD_PLATFORM, SQL_LOGIN, GkeIdentity
from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken
from neurosphere_adapters_cloudauth.tokens.providers import (
    SECRET_AGE_SECONDS,
    GoogleTokenProvider,
    ModelTokenProvider,
    RdsTokenProvider,
    SecretTokenProvider,
    bearer,
)
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.ports.tokens import AccessToken
from pydantic import SecretStr

RDS_HOST = f"ns.abc123xyz.{REGION}.rds.amazonaws.com"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def _identity_failed(error: BaseException) -> None:
    assert type(error) is WorkloadIdentityError
    assert error.reason == "workload_identity_unavailable"
    assert no_chain(error)
    assert CANARY not in error_text(error) and ROLE not in error_text(error)


# -- the projected token ---------------------------------------------------------------------------


def test_a_projected_token_is_read_again_each_time(tmp_path: Path) -> None:
    source = token_file(tmp_path, "vault")
    first = source.read()
    assert CANARY not in repr(first) and first.expires_on > time.time()
    replacement = token_file(tmp_path, "vault", jti="2")
    source._path.write_bytes(replacement._path.read_bytes())
    assert source.read() != first


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": ["https://kubernetes.default.svc"]},
        {"aud": ["vault", "https://kubernetes.default.svc"]},
        {"aud": []},
        {"aud": None},
        {"iss": "https://other.test"},
        {"iss": ISSUER + "/"},
        {"exp": 1},
        {"exp": "soon"},
        {"exp": None},
        {"exp": True},
        {"exp": "9999999999"},
    ],
    ids=repr,
)
def test_a_token_for_someone_else_or_expired_is_not_sent(
    tmp_path: Path, claims: dict[str, Any]
) -> None:
    if claims.get("exp") == "soon":  # a time in a parameter would make the test id unstable
        claims = {"exp": int(time.time()) + 5}
    with pytest.raises(WorkloadIdentityError) as caught:
        token_file(tmp_path, "vault", **claims).read()
    _identity_failed(caught.value)


@pytest.mark.parametrize(
    "content", [b"", b"a.b", b"a.%%%.c", b"\xff.\xff.\xff", b"a." + b"Z" * 20000 + b".c", None]
)
def test_an_unusable_token_file(tmp_path: Path, content: bytes | None) -> None:
    path = tmp_path / "token"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(WorkloadIdentityError) as caught:
        ProjectedToken(path, audience="vault", issuer=ISSUER).read()
    _identity_failed(caught.value)


# -- the cache -------------------------------------------------------------------------------------


async def test_the_cache_refreshes_before_expiry_and_never_hands_out_an_expired_token() -> None:
    clock, made = Clock(), 0
    cache = TokenCache(clock=clock)
    failing = False

    async def fetch() -> AccessToken:
        nonlocal made
        if failing:
            raise WorkloadIdentityError
        made += 1
        return AccessToken(token=SecretStr(f"{made}"), expires_on=int(clock.now) + 900)

    assert (await cache.get("a", fetch)).token.get_secret_value() == "1"
    clock.now += 599
    assert (await cache.get("a", fetch)).token.get_secret_value() == "1"
    clock.now += 2  # fewer than 300 seconds left
    failing = True
    assert (await cache.get("a", fetch)).token.get_secret_value() == "1"
    clock.now += 275  # still valid, but too close to its end
    with pytest.raises(WorkloadIdentityError):
        await cache.get("a", fetch)
    failing = False
    assert (await cache.get("a", fetch)).token.get_secret_value() == "2"


async def test_two_identities_never_share_a_token_and_the_cache_is_bounded() -> None:
    cache = TokenCache()

    def fetcher(name: str) -> Any:
        async def fetch() -> AccessToken:
            return AccessToken(token=SecretStr(name), expires_on=int(time.time()) + 3600)

        return fetch

    for number in range(MAX_ENTRIES * 2):
        key = ("role", str(number))
        assert (await cache.get(key, fetcher(f"t{number}"))).token.get_secret_value() == (
            f"t{number}"
        )
    assert repr(cache) == f"TokenCache(entries={MAX_ENTRIES})"


# -- AWS -------------------------------------------------------------------------------------------


def test_the_role_is_assumed_with_the_projected_token_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    capture_everything(caplog)
    # Everything the default chain would have used. None of it may show up.
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "ambient" + CANARY)
    monkeypatch.setenv("AWS_PROFILE", "developer")
    monkeypatch.setenv("AWS_ROLE_ARN", "arn:aws:iam::999999999999:role/ambient")
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://evil.test")
    monkeypatch.setenv("AWS_ENDPOINT_URL_STS", "https://evil.test")
    recorder = AwsRecorder({"sts": sts_answer()})
    credentials = eks(tmp_path, recorder)
    assert recorder.requests == []  # nothing until the first use
    frozen = credentials.get_frozen_credentials()
    assert frozen.secret_key == CANARY + "secret"
    request = recorder.requests[0]
    assert request.url == f"https://sts.{REGION}.amazonaws.com/"
    sent = parse_qs(request.body if isinstance(request.body, str) else request.body.decode())
    assert sent["Action"] == ["AssumeRoleWithWebIdentity"]
    assert sent["RoleArn"] == [ROLE]
    assert "Authorization" not in request.headers
    assert "ambient" not in str(dict(request.headers)) + str(sent)
    credentials.get_frozen_credentials()
    assert len(recorder.requests) == 1
    assert CANARY not in caplog.text and CANARY not in repr(credentials)


@pytest.mark.parametrize(
    "answer",
    [
        lambda _r: (403, "<ErrorResponse><Error><Code>AccessDenied</Code></Error></ErrorResponse>"),
        lambda _r: (200, CANARY),
        sts_answer("arn:aws:iam::999999999999:role/ns-api"),
        sts_answer(f"arn:aws:iam::{ACCOUNT}:role/another"),
        sts_answer(seconds=-5),
        sts_answer(seconds=14 * 3600),
        TimeoutError(ROLE + CANARY),
    ],
    ids=["denied", "malformed", "account", "role", "expired", "too_long", "timeout"],
)
def test_a_failed_exchange_leaks_nothing(
    tmp_path: Path, answer: Any, caplog: pytest.LogCaptureFixture
) -> None:
    capture_everything(caplog)
    with pytest.raises(WorkloadIdentityError) as caught:
        eks(tmp_path, AwsRecorder({"sts": answer})).get_frozen_credentials()
    assert CANARY not in error_text(caught.value) and ROLE not in error_text(caught.value)
    assert CANARY not in caplog.text and ROLE not in caplog.text


def test_credentials_are_refreshed_before_they_expire(tmp_path: Path) -> None:
    recorder = AwsRecorder({"sts": sts_answer(seconds=300)})  # inside botocore's refresh window
    credentials = eks(tmp_path, recorder)
    credentials.get_frozen_credentials()
    credentials.get_frozen_credentials()
    assert len(recorder.requests) >= 2


def test_a_host_is_built_for_listed_regions_and_services_only() -> None:
    assert aws_endpoint("kms", REGION) == f"https://kms.{REGION}.amazonaws.com"
    for service, region in (("kms", "us-gov-west-1"), ("kms", "x.evil.test/"), ("s3", REGION)):
        with pytest.raises(ValueError, match="not a service"):
            aws_endpoint(service, region)
        with pytest.raises(ValueError, match="not a service"):
            aws_client(service, region, None)


def test_a_referenced_key_pair_is_signed_without_a_session_token() -> None:
    pairs = iter([("id-1", CANARY), ("id-2", CANARY)])
    credentials = referenced_credentials(lambda: next(pairs))
    frozen = credentials.get_frozen_credentials()
    assert (frozen.access_key, frozen.secret_key) == ("id-1", CANARY)
    assert not frozen.token

    def failing() -> tuple[str, str]:
        raise RuntimeError(CANARY)

    with pytest.raises(WorkloadIdentityError) as caught:
        referenced_credentials(failing).get_frozen_credentials()
    assert CANARY not in error_text(caught.value)


def _rds(**changes: Any) -> RdsTokenProvider:
    options: dict[str, Any] = {
        "host": RDS_HOST,
        "port": 5432,
        "user": "ns_app",
        "region": REGION,
        "role": ROLE,
        **changes,
    }
    return RdsTokenProvider(Credentials("AKID", CANARY, "session"), **options)


async def test_the_rds_token_is_the_one_botocore_makes(monkeypatch: pytest.MonkeyPatch) -> None:
    import datetime as real

    import botocore.auth
    from boto3.session import Session

    class Frozen(real.datetime):
        @classmethod
        def utcnow(cls) -> real.datetime:
            return real.datetime(2026, 12, 28, 12, 0, 0)

        @classmethod
        def now(cls, tz: Any = None) -> real.datetime:
            return real.datetime(2026, 12, 28, 12, 0, 0, tzinfo=tz)

    if hasattr(botocore.auth, "get_current_datetime"):
        monkeypatch.setattr(
            botocore.auth, "get_current_datetime", lambda *_a, **_k: Frozen.utcnow()
        )
    else:
        monkeypatch.setattr(botocore.auth.datetime, "datetime", Frozen)
    client = Session("AKID", CANARY, "session", region_name=REGION).client("rds")
    theirs = client.generate_db_auth_token(RDS_HOST, 5432, "ns_app", REGION)
    ours = (await _rds().get_token()).token.get_secret_value()
    left, right = urlsplit("//" + ours), urlsplit("//" + theirs)
    assert left[:3] == right[:3] and left.netloc == f"{RDS_HOST}:5432"
    assert parse_qs(left.query) == parse_qs(right.query)
    assert parse_qs(left.query)["X-Amz-Expires"] == ["900"]


async def test_the_rds_token_is_fresh_for_every_new_connection() -> None:
    provider = _rds()
    clock = Clock()
    provider._clock = provider._cache._clock = clock
    first = await provider.get_token()
    assert first.expires_on == int(clock.now) + 900
    assert await provider.get_token() is first
    clock.now += 601
    second = await provider.get_token()
    assert second.expires_on == int(clock.now) + 900
    with pytest.raises(WorkloadIdentityError):
        await provider.get_token("https://www.googleapis.com/auth/cloud-platform")


@pytest.mark.parametrize(
    "change",
    [
        {"host": "db.example.test"},
        {"host": f"evil.test/.{REGION}.rds.amazonaws.com"},
        {"host": f"{REGION}.rds.amazonaws.com"},
        {"host": "ns.abc.us-east-1.rds.amazonaws.com"},
        {"host": RDS_HOST + ".evil.test"},
        {"port": 0},
        {"user": "x&Action=y"},
        {"region": "us-gov-west-1", "host": "ns.abc.us-gov-west-1.rds.amazonaws.com"},
    ],
    ids=repr,
)
def test_an_rds_token_is_made_for_an_rds_endpoint_only(change: dict[str, Any]) -> None:
    with pytest.raises(PortUnavailableError) as caught:
        _rds(**change)
    assert caught.value.reason == "cloudauth_config"


async def test_the_msk_token_has_the_shape_of_the_aws_signer() -> None:
    token = MskToken(Credentials("AKID", CANARY, "session"), region=REGION, role=ROLE)
    text = await token.token()
    assert re.fullmatch(r"[A-Za-z0-9_-]+", text)
    url = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode()
    parts, query = urlsplit(url), parse_qs(urlsplit(url).query)
    assert (parts.scheme, parts.netloc) == ("https", f"kafka.{REGION}.amazonaws.com")
    assert query["Action"] == ["kafka-cluster:Connect"]
    assert query["X-Amz-Expires"] == ["900"]
    assert f"/{REGION}/kafka-cluster/aws4_request" in query["X-Amz-Credential"][0]
    assert query["User-Agent"] == ["neurosphere"] and "X-Amz-Signature" in query
    assert CANARY not in url


async def test_a_signing_failure_is_a_reason_code(tmp_path: Path) -> None:
    broken = eks(tmp_path, AwsRecorder({"sts": lambda _r: (500, CANARY)}))
    provider = RdsTokenProvider(
        broken, host=RDS_HOST, port=5432, user="ns", region=REGION, role=ROLE
    )
    with pytest.raises(WorkloadIdentityError) as caught:
        await provider.get_token()
    _identity_failed(caught.value)
    with pytest.raises(WorkloadIdentityError) as caught:
        await MskToken(broken, region=REGION, role=ROLE).token()
    _identity_failed(caught.value)


# -- Google ----------------------------------------------------------------------------------------


def test_the_metadata_server_is_asked_for_the_configured_account(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    capture_everything(caplog)
    for name in ("GCE_METADATA_HOST", "GCE_METADATA_ROOT", "HTTP_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://evil.test")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/tmp/developer.json")  # noqa: S108
    transport, seen = metadata_transport()
    access = GkeIdentity(SUBJECT, transport=transport).fetch(CLOUD_PLATFORM)
    assert [str(r.url).split("?")[0] for r in seen] == [
        "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/"
        + leaf
        for leaf in ("email", "token")
    ]
    assert all(r.headers["metadata-flavor"] == "Google" for r in seen)
    assert seen[1].url.params["scopes"] == CLOUD_PLATFORM
    assert 3500 < access.expires_on - time.time() < 3700
    assert CANARY not in repr(access) + caplog.text


@pytest.mark.parametrize(
    "options",
    [
        {"email": "123-compute@developer.gserviceaccount.com"},
        {"email": f"{PROJECT}.svc.id.goog"},
        {"token": ""},
        {"token": "two words"},
        {"lifetime": 0},
        {"lifetime": "3599"},
        {"lifetime": 10**9},
        {"status": 404},
    ],
    ids=repr,
)
def test_another_account_or_a_strange_answer_is_refused(options: dict[str, Any]) -> None:
    with pytest.raises(WorkloadIdentityError) as caught:
        gke(**options).fetch(CLOUD_PLATFORM)
    _identity_failed(caught.value)


@pytest.mark.parametrize("scopes", [(), ("https://evil.test/auth/x",), (CLOUD_PLATFORM, "openid")])
def test_only_google_scopes_are_requested(scopes: tuple[str, ...]) -> None:
    transport, seen = metadata_transport()
    with pytest.raises(WorkloadIdentityError):
        GkeIdentity(SUBJECT, transport=transport).fetch(*scopes)
    assert seen == []


def test_an_answer_without_the_google_header_is_refused() -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, text=SUBJECT))
    with pytest.raises(WorkloadIdentityError):
        GkeIdentity(SUBJECT, transport=transport).fetch(CLOUD_PLATFORM)


async def test_the_database_scope_and_the_model_scope_are_separate_tokens() -> None:
    transport, seen = metadata_transport()
    provider = GoogleTokenProvider(GkeIdentity(SUBJECT, transport=transport))
    database, model = await provider.get_token(), await provider.get_token(CLOUD_PLATFORM)
    assert database.token != model.token
    asked = [r.url.params["scopes"] for r in seen if "scopes" in r.url.params]
    assert asked == [SQL_LOGIN, CLOUD_PLATFORM]
    assert await provider.get_token() is database


def test_the_google_client_library_credentials(caplog: pytest.LogCaptureFixture) -> None:
    from google.auth.exceptions import TransportError

    capture_everything(caplog)
    credentials = GkeCredentials(gke(), CLOUD_PLATFORM)
    assert not credentials.valid
    headers: dict[str, str] = {}
    credentials.before_request(None, "GET", "https://storage.googleapis.com/", headers)
    assert credentials.valid and CANARY in headers["authorization"]
    assert CANARY not in repr(credentials) + caplog.text
    with pytest.raises(TransportError) as caught:
        GkeCredentials(gke(status=500), CLOUD_PLATFORM).refresh(None)
    assert no_chain(caught.value) and CANARY not in error_text(caught.value)


async def test_the_managed_kafka_token_has_the_shape_of_googles_provider() -> None:
    text = await ManagedKafkaToken(gke(token=CANARY)).token()
    header, claims, access = (
        base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode() for part in text.split(".")
    )
    assert json.loads(header) == {"typ": "JWT", "alg": "GOOG_OAUTH2_TOKEN"}
    body = json.loads(claims)
    assert (body["iss"], body["sub"]) == ("Google", SUBJECT)
    assert body["iat"] < body["exp"]
    assert access == CANARY


async def test_the_projected_kafka_token(tmp_path: Path) -> None:
    assert (await ProjectedKafkaToken(token_file(tmp_path, "kafka")).token()).endswith(CANARY)
    with pytest.raises(WorkloadIdentityError):
        await ProjectedKafkaToken(token_file(tmp_path, "kafka", aud="other")).token()


@pytest.mark.parametrize(
    ("servers", "suffixes", "accepted"),
    [
        (f"b-1.x.c2.kafka.{REGION}.amazonaws.com:9098", MskToken.broker_suffixes(REGION), True),
        (
            f"boot-1.c1.kafka-serverless.{REGION}.amazonaws.com:9098",
            MskToken.broker_suffixes(REGION),
            True,
        ),
        ("b-1.x.c2.kafka.us-east-1.amazonaws.com:9098", MskToken.broker_suffixes(REGION), False),
        (
            f"b-1.x.c2.kafka.{REGION}.amazonaws.com:9098,evil.test:9098",
            MskToken.broker_suffixes(REGION),
            False,
        ),
        (f"evilkafka.{REGION}.amazonaws.com:9098", MskToken.broker_suffixes(REGION), False),
        ("", MskToken.broker_suffixes(REGION), False),
        (
            f"bootstrap.c.europe-west1.managedkafka.{PROJECT}.cloud.goog:9092",
            ManagedKafkaToken.broker_suffixes(frozenset({PROJECT})),
            True,
        ),
        (
            "bootstrap.c.europe-west1.managedkafka.another.cloud.goog:9092",
            ManagedKafkaToken.broker_suffixes(frozenset({PROJECT})),
            False,
        ),
        ("broker:9092", ManagedKafkaToken.broker_suffixes(frozenset()), False),
    ],
)
def test_a_broker_token_goes_to_brokers_of_the_provider_only(
    servers: str, suffixes: tuple[str, ...], accepted: bool
) -> None:
    environ = {"NS_KAFKA_BOOTSTRAP_SERVERS": servers}
    if accepted:
        check_brokers(environ, suffixes)
        return
    with pytest.raises(PortUnavailableError) as caught:
        check_brokers(environ, suffixes)
    assert caught.value.reason == "cloudauth_config"


# -- secrets as tokens -----------------------------------------------------------------------------


class Secrets:
    def __init__(self) -> None:
        self.value, self.reads, self.failure = CANARY + "1", 0, None

    async def read(self, reference: CredentialReference) -> SecretStr:
        self.reads += 1
        if self.failure is not None:
            raise self.failure
        return SecretStr(self.value)


REFERENCE = CredentialReference.model_validate(
    {
        "kind": "kubernetes_secret",
        "kubernetes_secret_name": "db",
        "kubernetes_secret_key": "password",
    }
)


async def test_a_rotated_secret_is_used_within_the_documented_time() -> None:
    clock, secrets = Clock(), Secrets()
    provider = SecretTokenProvider(secrets, REFERENCE, clock=clock)
    assert (await provider.get_token()).token.get_secret_value() == CANARY + "1"
    secrets.value = CANARY + "2"
    clock.now += SECRET_AGE_SECONDS - 1
    assert (await provider.get_token()).token.get_secret_value() == CANARY + "1"
    clock.now += 1
    assert (await provider.get_token()).token.get_secret_value() == CANARY + "2"
    assert secrets.reads == 2


@pytest.mark.parametrize("failure", [RuntimeError(CANARY), PortUnavailableError("x", CANARY)])
async def test_a_failed_read_never_serves_the_old_secret(failure: Exception) -> None:
    clock, secrets = Clock(), Secrets()
    provider = SecretTokenProvider(secrets, REFERENCE, clock=clock)
    await provider.get_token()
    clock.now += SECRET_AGE_SECONDS
    secrets.failure = failure  # type: ignore[assignment]
    for _ in range(2):
        with pytest.raises(DependencyTransientError) as caught:
            await provider.get_token()
        assert caught.value.reason == "credential_unavailable"
        assert no_chain(caught.value) and CANARY not in error_text(caught.value)
    assert CANARY not in repr(provider)


async def test_the_model_provider_chooses_by_scope() -> None:
    secret = SecretTokenProvider(Secrets(), REFERENCE)
    both = ModelTokenProvider(GoogleTokenProvider(gke()), secret)
    assert (await both.get_token()).token.get_secret_value() == CANARY + "1"
    assert (await both.get_token(CLOUD_PLATFORM)).token != (await both.get_token()).token
    with pytest.raises(WorkloadIdentityError):
        await ModelTokenProvider(None, secret).get_token(CLOUD_PLATFORM)
    with pytest.raises(PortUnavailableError) as caught:
        ModelTokenProvider(None, None)
    assert caught.value.reason == "model_credential_unconfigured"
    assert await bearer(secret)() == CANARY + "1"
    await both.close()
