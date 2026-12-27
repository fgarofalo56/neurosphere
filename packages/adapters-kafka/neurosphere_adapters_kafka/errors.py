"""Kafka failures as the neutral taxonomy. No message echoes broker text, host or settings.

``translating_kafka`` raises ``from None``: driver messages carry host and topic names, so the
original must not be printed as the cause. The exception class name is kept for diagnosis.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Final

from aiokafka import errors as kafka
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InternalError,
    NeuroSphereError,
    PayloadTooLargeError,
)

__all__ = [
    "REASON_UNAVAILABLE",
    "breaks_producer",
    "is_retriable",
    "translate_kafka_error",
    "translating_kafka",
]

REASON_UNAVAILABLE: Final = "kafka_unavailable"

_FORBIDDEN: Final = (
    kafka.TopicAuthorizationFailedError,
    kafka.GroupAuthorizationFailedError,
    kafka.ClusterAuthorizationFailedError,
    kafka.AuthenticationFailedError,
    kafka.SaslAuthenticationFailed,
)
_TOO_LARGE: Final = (
    kafka.MessageSizeTooLargeError,
    kafka.RecordTooLargeError,
    kafka.RecordListTooLargeError,
)
#: Transient whatever their ``retriable`` flag says.
_UNREACHABLE: Final = (
    kafka.KafkaConnectionError,
    kafka.KafkaTimeoutError,
    kafka.KafkaUnavailableError,
    kafka.NodeNotReadyError,
    OSError,
    TimeoutError,
)


#: The idempotent producer's own state is unusable (or it was retired under a waiting send).
#: A new producer gets a new id and sequence, so for the caller these are worth retrying.
_PRODUCER_STATE: Final = (
    kafka.OutOfOrderSequenceNumber,
    kafka.InvalidProducerEpoch,
    kafka.InvalidProducerIdMapping,
    kafka.UnknownProducerId,
    kafka.ProducerFenced,
    kafka.ProducerClosed,
)


def breaks_producer(exc: BaseException, *, delivered: bool) -> bool:
    """Whether the producer that raised ``exc`` must be replaced.

    aiokafka advances a partition's sequence before it sends and never takes it back, so after any
    final refusal of a batch (``delivered``) the broker rejects everything that follows. An error
    from ``send`` itself consumed no sequence, except that a dead sender reports through it.
    """
    if isinstance(exc, _PRODUCER_STATE):
        return True
    if not isinstance(exc, kafka.KafkaError) or is_retriable(exc):
        return False
    return delivered or not isinstance(exc, _TOO_LARGE)


def is_retriable(exc: BaseException) -> bool:
    if isinstance(exc, _FORBIDDEN):
        return False
    return isinstance(exc, _UNREACHABLE) or (
        isinstance(exc, kafka.KafkaError) and bool(exc.retriable)
    )


def translate_kafka_error(exc: BaseException) -> NeuroSphereError | None:
    """The taxonomy error for ``exc``; ``None`` when it is no broker or transport failure."""
    if isinstance(exc, NeuroSphereError):
        return exc
    name = type(exc).__name__
    if isinstance(exc, _FORBIDDEN):
        return ForbiddenError(f"the broker refused the credential or the operation ({name})")
    if isinstance(exc, _TOO_LARGE):
        return PayloadTooLargeError(f"a message is larger than the broker accepts ({name})")
    if isinstance(exc, _PRODUCER_STATE):
        return DependencyTransientError(
            f"the producer has to be replaced ({name})", reason=REASON_UNAVAILABLE
        )
    if is_retriable(exc):
        return DependencyTransientError(
            f"the broker is unreachable or timed out ({name})", reason=REASON_UNAVAILABLE
        )
    if isinstance(exc, kafka.KafkaError):
        return InternalError(f"the broker rejected a request ({name})", reason="kafka_error")
    return None


@contextmanager
def translating_kafka() -> Iterator[None]:
    """Re-raise mapped failures as taxonomy errors; anything else passes through unchanged."""
    try:
        yield
    except NeuroSphereError:
        raise
    except Exception as exc:
        mapped = translate_kafka_error(exc)
        if mapped is None:
            raise
        raise mapped from None
