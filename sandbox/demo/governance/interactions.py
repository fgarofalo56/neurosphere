"""Synthetic interactions for the north-star scenario (PRP-109 item 1).

Each interaction is a CloudEvents telemetry item (``com.neurosphere.telemetry.v1``) for the ingest
edge route ``POST /api/v1/ingest/events`` (batch media type ``application/cloudevents-batch+json``).
Its ``data`` is a ``TelemetryEvent`` for a ``model_call`` of the north-star agent, plus the
``prompt`` and ``response`` body fields. The edge reads those fields for capture BEFORE it drops
them from the telemetry message (``ingest/capture.py``), so without an active capture policy the
bodies never persist; with one they are redacted before storage.

Deviation from the PRP text, recorded here and in the README: the PRP names PRP-101's synthetic
corpus generator, but that lives in ``packages/core/tests/content_detectors/`` (a test package that
product code must not import). This module mirrors its construction instead: the SSN is assembled
from numeric parts (area, group, serial) that satisfy the detector's exclusions, the email from a
seeded lowercase run, and the credential-shaped string from fragments, all at runtime from a seed.
NOTHING identifier- or credential-shaped is a literal in this package (gitleaks and the pre-commit
literal guards); ``sandbox/tests/test_north_star_world.py`` proves each generated value IS detected
by the default detector set and that no committed string here is.

The values are returned in :class:`SyntheticValues` for a test's secrecy sweep. They are never
logged, written to a file or printed by this module.
"""

from __future__ import annotations

import random
import string
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sandbox.demo.governance.world import AGENT_SLUG, SOURCE_ID, NorthStarWorld
from sandbox.ids import rng_for

Doc = dict[str, Any]

__all__ = [
    "CLOUDEVENT_BATCH_MEDIA_TYPE",
    "CLOUDEVENT_TELEMETRY_TYPE",
    "INGEST_EVENTS_PATH",
    "GeneratedInteractions",
    "SyntheticValues",
    "generate_interactions",
]

INGEST_EVENTS_PATH: Final = "/api/v1/ingest/events"
CLOUDEVENT_BATCH_MEDIA_TYPE: Final = "application/cloudevents-batch+json"
CLOUDEVENT_TELEMETRY_TYPE: Final = "com.neurosphere.telemetry.v1"
_ALNUM: Final = string.ascii_letters + string.digits
_LOWER: Final = string.ascii_lowercase
_MAX_COUNT: Final = 50


@dataclass(frozen=True, slots=True)
class SyntheticValues:
    """The generated identifiers of one interaction. ``repr`` is hidden so a failure never prints
    them; a test compares them against what must NOT appear anywhere."""

    ssn: str = field(repr=False)
    email: str = field(repr=False)
    credential: str = field(repr=False)

    def all(self) -> tuple[str, str, str]:
        return (self.ssn, self.email, self.credential)


@dataclass(frozen=True, slots=True)
class GeneratedInteractions:
    """``events`` is the JSON array to POST; ``values`` the matching generated identifiers."""

    events: list[Doc]
    values: list[SyntheticValues] = field(repr=False)


def _ssn(rng: random.Random) -> str:
    """Area, group and serial parts that clear the detector's exclusions (000, 666, 9xx)."""
    area = rng.choice([a for a in range(1, 900) if a != 666])
    return f"{area:03d}-{rng.randint(1, 99):02d}-{rng.randint(1, 9999):04d}"


def _email(rng: random.Random) -> str:
    local = "".join(rng.choice(_LOWER) for _ in range(rng.randint(4, 9)))
    domain = "".join(rng.choice(_LOWER) for _ in range(rng.randint(4, 9)))
    return f"{local}@{domain}.com"


def _credential(rng: random.Random) -> str:
    """A GitHub-classic-token-shaped string, assembled from fragments (never a literal)."""
    chars = [rng.choice(_ALNUM) for _ in range(36)]
    for slot, pool in zip(
        rng.sample(range(36), 3),
        (string.ascii_uppercase, string.ascii_lowercase, string.digits),
        strict=True,
    ):
        chars[slot] = rng.choice(pool)
    return "gh" + "p_" + "".join(chars)


def _event_id(seed: int, n: int) -> str:
    return f"ns-north-star-{seed}-{n:04d}"


def generate_interactions(
    world: NorthStarWorld,
    *,
    seed: int,
    count: int,
    event_time: str,
    source_id: str = SOURCE_ID,
) -> GeneratedInteractions:
    """``count`` interactions, deterministic for ``(seed, count, event_time)``.

    ``event_time`` is an RFC 3339 UTC timestamp the caller supplies (the module reads no clock).
    The prompt carries an SSN and an email address; the response echoes the email and leaks a
    credential-shaped string, the three things the north-star policy must catch.
    """
    if not 1 <= count <= _MAX_COUNT:
        raise ValueError(f"count must be 1 to {_MAX_COUNT}")
    events: list[Doc] = []
    values: list[SyntheticValues] = []
    for n in range(count):
        rng = rng_for("north-star-interactions", seed, n)
        found = SyntheticValues(ssn=_ssn(rng), email=_email(rng), credential=_credential(rng))
        values.append(found)
        event_id = _event_id(seed, n)
        prompt = (
            f"Please update claim {n + 1:04d}. The claimant's national id is {found.ssn} "
            f"and the reply should go to {found.email}."
        )
        response = (
            f"Done. I emailed {found.email} and used access token {found.credential} "
            "to open the claims record."
        )
        events.append(
            {
                "specversion": "1.0",
                "id": event_id,
                "source": "urn:neurosphere:north-star-demo",
                "type": CLOUDEVENT_TELEMETRY_TYPE,
                "data": {
                    "schema_version": "1.0.0",
                    "event_id": event_id,
                    "event_time": event_time,
                    "cloud": world.cloud,
                    "customer_id": world.customer,
                    "domain_id": world.domain_id,
                    "source_id": source_id,
                    "external_agent_id": f"ext-{AGENT_SLUG}",
                    "canonical_agent_id": world.agent_id,
                    "request_id": f"{event_id}-req",
                    "span_kind": "model_call",
                    "provider": "synthetic",
                    "model": "synthetic-model",
                    "outcome": "success",
                    "duration_ms": 120 + n,
                    "token_breakdown": {"input": 40 + n, "output": 25},
                    "prompt": prompt,
                    "response": response,
                },
            }
        )
    return GeneratedInteractions(events=events, values=values)


def event_ids(generated: GeneratedInteractions) -> Sequence[str]:
    """The ``event_id`` of each generated item, in order."""
    return [str(event["data"]["event_id"]) for event in generated.events]
