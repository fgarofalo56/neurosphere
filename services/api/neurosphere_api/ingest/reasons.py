"""Closed set of ingest reason codes (the ``reason`` of an error or a per-item outcome)."""

from __future__ import annotations

from enum import StrEnum


class ReasonCode(StrEnum):
    # Whole-request failures: invalid_schema (422).
    BODY_TOO_LARGE = "body_too_large"
    DEPTH_EXCEEDED = "depth_exceeded"
    MALFORMED_JSON = "malformed_json"
    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    INVALID_ENVELOPE = "invalid_envelope"
    # Whole-request failures: forbidden (403).
    CLAIM_MISMATCH = "claim_mismatch"
    CLOUD_MISMATCH = "cloud_mismatch"
    # Whole-request failure: rate_limited (429).
    RATE_LIMITED = "rate_limited"
    # Whole-request failure: rate_limited (429), in-flight cap reached (PRP-84).
    INGEST_OVERLOADED = "ingest_overloaded"
    # Per-item rejections.
    INVALID_EVENT = "invalid_event"
    MISSING_TIME = "missing_time"
    INVALID_TRACE_ID = "invalid_trace_id"
    INVALID_METRIC_VALUE = "invalid_metric_value"
    INVALID_CLOUDEVENT = "invalid_cloudevent"
    UNSUPPORTED_EVENT_TYPE = "unsupported_event_type"
    # Cost data request_id disagrees with the nsrequestid extension (#31).
    REQUEST_ID_MISMATCH = "request_id_mismatch"
    # kind=invoiced from a producer source not registered as billing (#27).
    INVOICED_NOT_BILLING = "invoiced_not_billing"
    # Producer-reported observation_source disagrees with its registration (#169).
    OBSERVATION_SOURCE_MISMATCH = "observation_source_mismatch"
    # Per-item "ignored": valid input that the documented subset does not map.
    UNSUPPORTED_METRIC_TYPE = "unsupported_metric_type"
    UNMAPPED_METRIC_NAME = "unmapped_metric_name"
    UNSUPPORTED_TEMPORALITY = "unsupported_temporality"


class ContentDropReason(StrEnum):
    """Why content was dropped although capture was active: content pushed to
    ``POST /interactions`` or, for ``government_unverified`` only, content on any route.

    Counted under ``dropped_reasons`` on the capture status, never returned to the producer.
    """

    ENVELOPE_INVALID = "envelope_invalid"
    CLOUD_MISMATCH = "cloud_mismatch"
    SOURCE_ID_MISMATCH = "source_id_mismatch"
    EVENT_ID_MISMATCH = "event_id_mismatch"
    TRACE_ID_MISMATCH = "trace_id_mismatch"
    DUPLICATE_PART = "duplicate_part"
    # Every part sent is blank, or so short a cut part that none of it may be stored.
    BLANK_CONTENT = "blank_content"
    # No part sent is one the policy allows.
    NO_ALLOWED_PART = "no_allowed_part"
    # The telemetry event itself was rejected, so there is nothing to attach content to.
    EVENT_REJECTED = "event_rejected"
    # A gateway source in Government: not supported until verified (as on its status row).
    GOVERNMENT_UNVERIFIED = "government_unverified"
