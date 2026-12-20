"""Alert rules and incidents (PRP-132): rule evaluation, grouping, lifecycle and stores.

The Cosmos store lives in :mod:`neurosphere_core.incidents.cosmos_store` (imported on demand, so
importing this package never pulls the Azure SDK).
"""

from neurosphere_core.incidents.grouping import (
    GroupOutcome,
    build_entry,
    incident_title,
    mark_cleared,
    open_or_append,
    with_changes,
)
from neurosphere_core.incidents.lifecycle import check_editable, check_transition
from neurosphere_core.incidents.models import (
    ACTIVE_STATUSES,
    MAX_COMMENT_LENGTH,
    MAX_RULES_PER_CUSTOMER,
    SUPPORTED_SOURCES,
    AlertRule,
    AlertSignal,
    Incident,
    IncidentTimelineEntry,
    StoredEntry,
    StoredGroup,
    StoredIncident,
    StoredRule,
    TicketRef,
    group_key,
    incident_canonical_id,
    incident_id_for,
    rule_canonical_id,
)
from neurosphere_core.incidents.rules import build_rule, check_rule_scope
from neurosphere_core.incidents.store import (
    AlertRuleStore,
    IncidentDocuments,
    IncidentStore,
    IncidentStores,
    InMemoryIncidentDocuments,
    in_memory_incident_stores,
    incident_stores_over,
)

__all__ = [
    "ACTIVE_STATUSES",
    "MAX_COMMENT_LENGTH",
    "MAX_RULES_PER_CUSTOMER",
    "SUPPORTED_SOURCES",
    "AlertRule",
    "AlertRuleStore",
    "AlertSignal",
    "GroupOutcome",
    "InMemoryIncidentDocuments",
    "Incident",
    "IncidentDocuments",
    "IncidentStore",
    "IncidentStores",
    "IncidentTimelineEntry",
    "StoredEntry",
    "StoredGroup",
    "StoredIncident",
    "StoredRule",
    "TicketRef",
    "build_entry",
    "build_rule",
    "check_editable",
    "check_rule_scope",
    "check_transition",
    "group_key",
    "in_memory_incident_stores",
    "incident_canonical_id",
    "incident_id_for",
    "incident_stores_over",
    "incident_title",
    "mark_cleared",
    "open_or_append",
    "rule_canonical_id",
    "with_changes",
]
