"""API-local port names: stores and clients the API builds that have no core ``PortName``.

``neurosphere_core.platform.registry.PortName`` is a closed enum owned by the platform
boundary. Values here never equal a ``PortName`` value (the registry keys on the string), so one
registry holds both families. ``ctx.port`` accepts either enum.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = ["ApiPortName"]


class ApiPortName(StrEnum):
    # Shared clients (owned by the Azure provider).
    cosmos_client = "api_cosmos_client"
    cosmos_database = "api_cosmos_database"
    sync_cosmos_client = "api_sync_cosmos_client"
    # Credentials and data-plane clients (the caller closes what it creates, as today).
    credential = "api_credential"
    blob_container_client = "api_blob_container_client"
    search_client = "api_search_client"
    search_index_client = "api_search_index_client"
    eventhub_producer = "api_eventhub_producer"
    # Stores without a core PortName.
    conversation_store = "api_conversation_store"
    report_store = "api_report_store"
    sandbox_store = "api_sandbox_store"
    audit_search_store = "api_audit_search_store"
    apply_record_lookup = "api_apply_record_lookup"
    apim_record_store = "api_apim_record_store"
    binding_store = "api_binding_store"
    policy_definition_store = "api_policy_definition_store"
    violation_store = "api_violation_store"
    exception_store = "api_exception_store"
    evaluation_status_store = "api_evaluation_status_store"
    interaction_index = "api_interaction_index"
    capture_policy_store = "api_capture_policy_store"
    job_store = "api_job_store"
    hold_registry = "api_hold_registry"
    request_queue = "api_request_queue"
    outbox_store = "api_outbox_store"
    source_status_store = "api_source_status_store"
    revision_store = "api_revision_store"
    #: PRP-117: the estate connector status repository (``connector_status`` container).
    estate_status_store = "api_estate_status_store"
    feedback_store = "api_feedback_store"
