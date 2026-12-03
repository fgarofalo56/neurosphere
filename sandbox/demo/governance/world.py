"""The governance demo world for the north-star scenario (PRP-109 item 1).

Deterministic and offline: nothing here touches the network, a clock or a random source, so two
builds of the same ``(cloud, customer)`` are byte-identical. Every body is validated by
constructing the PRP-99 contract models (the same models the API validates against), so a
contract change breaks the build, not the live run.

The world is the north-star cast on top of the PRP-71 demo world (``make demo-up``), which already
holds the ``support`` domain these entities live in:

* synthetic agent ``north-star-assistant`` and its DRAFT agent version (``-v1``): a claims
  correspondence assistant, so it belongs in the customer-support domain, and the support domain
  already carries personal-data assets (the demo world's ``us-customer-records``);
* data asset ``north-star-claims-store`` with ``sensitivity_categories: [pii]``;
* governance policy ``north-star-pii-in-prompts``: a ``content_rule`` on ``us_ssn`` and
  ``email_address`` plus a ``data_sensitivity_access`` rule (draft; PRP-105 publishes through an
  approved action, never by a seed);
* capture policy ``north-star-capture`` as a body in state ``proposed``. It is NEVER seeded
  active and the seed does not write it: item 4 proposes it through a ``capture_policy_change``
  action and a second steward approves the activation;
* notification channel ``north-star-sink`` (``local_sink``, compose service URL) and a
  ``domain_steward`` subscription for ``policy_violation_opened``.

Ids follow the PRP-71 scheme ``<cloud>:<customer>:sandbox:<type>:<slug>``. No identifier- or
credential-shaped value is a literal in this package (see ``interactions.py``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Final

from neurosphere_contracts.admin.v1.system_setting import SystemSetting
from neurosphere_contracts.catalog.v1 import agent, agent_version, grounding_source
from neurosphere_contracts.interactions.v1.capture_policy import CapturePolicy
from neurosphere_contracts.notifications.v1.notification_channel import NotificationChannel
from neurosphere_contracts.notifications.v1.notification_subscription import (
    NotificationSubscription,
)
from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_core.classification import DEFAULT_SET_VERSION

from sandbox.config import CATALOG_SOURCE, DEFAULT_CUSTOMER, REGIONS, SCHEMA_VERSION
from sandbox.ids import canonical_id

Doc = dict[str, Any]

__all__ = [
    "AGENT_SLUG",
    "AGENT_VERSION_SLUG",
    "ASSET_SLUG",
    "CAPTURE_POLICY_ID",
    "CHANNEL_ID",
    "CONTENT_CONTAINER",
    "DOMAIN_SLUG",
    "POLICY_ID",
    "SINK_PORT",
    "SINK_SERVICE",
    "SOURCE_ID",
    "SUBSCRIPTION_ID",
    "NorthStarWorld",
    "build_north_star_world",
    "dump_world",
]

#: The demo-world domain the cast lives in (documented in ``README.md``).
DOMAIN_SLUG: Final = "support"
AGENT_SLUG: Final = "north-star-assistant"
AGENT_VERSION_SLUG: Final = "north-star-assistant-v1"
ASSET_SLUG: Final = "north-star-claims-store"
POLICY_ID: Final = "north-star-pii-in-prompts"
CAPTURE_POLICY_ID: Final = "north-star-capture"
CHANNEL_ID: Final = "north-star-sink"
SUBSCRIPTION_ID: Final = "north-star-steward-violations"
#: The ingest source the demo traffic arrives on (the dev producer's source, ``infra/dev``).
SOURCE_ID: Final = "dev-source"
#: The compose service that receives deliveries, and the port it listens on inside the network.
SINK_SERVICE: Final = "notification-sink"
SINK_PORT: Final = 8099
SINK_PATH: Final = "/deliveries"
_CREATED_AT: Final = "2026-09-01T00:00:00Z"
_SEMVER: Final = "0.1.0"
CONTENT_CONTAINER: Final = "ns-interaction-content"
_RETENTION_CLASS: Final = "synthetic-demo"
_CAPTURE_PARTS: Final = ("prompt", "response")
_CONTENT_RULE_CATEGORIES: Final = ("us_ssn", "email_address")


@dataclass(frozen=True, slots=True)
class NorthStarWorld:
    """Every north-star body, keyed by role. ``ids`` is the stable id table the README lists."""

    cloud: str
    customer: str
    domain_id: str
    agent_id: str
    agent_version_id: str
    asset_id: str
    agent: Doc
    agent_version: Doc
    data_asset: Doc
    #: ``POST .../governance/policy/domains/{domain}/policies`` body (a draft).
    policy_create: Doc
    #: A full ``PolicyDefinition`` document of the same draft (contract-validated).
    policy_definition: Doc
    #: A ``CapturePolicy`` body in state ``proposed`` (never active).
    capture_policy: Doc
    channel: Doc
    subscription: Doc
    #: ``system_setting`` bodies the channel and the capture path need (see ``README.md``: no
    #: public route stores these two keys yet, so the seed reports them blocked).
    notifications_setting: Doc
    interaction_capture_setting: Doc
    ids: dict[str, str] = field(default_factory=dict)

    @property
    def sink_url(self) -> str:
        return str(self.channel["local_sink_url"])


def _digest(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _guid(label: str) -> str:
    h = _digest(label)
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def _dump(model: Any) -> Doc:
    result: Doc = model.model_dump(mode="json", exclude_none=True)
    return result


def sink_url() -> str:
    """The channel's ``local_sink_url``: the compose service name, never ``localhost``."""
    return f"http://{SINK_SERVICE}:{SINK_PORT}{SINK_PATH}"


def build_north_star_world(
    cloud: str = "commercial", customer: str = DEFAULT_CUSTOMER
) -> NorthStarWorld:
    """Build and contract-validate the whole world. Pure and deterministic."""
    if cloud not in REGIONS:
        raise ValueError("cloud must be commercial or government")

    def cid(type_: str, slug: str) -> str:
        return canonical_id(cloud, customer, CATALOG_SOURCE, type_, slug)

    domain_id = cid("domain", DOMAIN_SLUG)
    agent_id = cid("agent", AGENT_SLUG)
    version_id = cid("agent_version", AGENT_VERSION_SLUG)
    asset_id = cid("grounding_source", ASSET_SLUG)

    def common(ident: str, entity_type: str, status: str) -> Doc:
        return {
            "schema_version": SCHEMA_VERSION,
            "id": ident,
            "entity_type": entity_type,
            "version": 1,
            "etag": '"ns-' + _digest(ident)[:16] + '"',
            "lifecycle_status": status,
            "created_at": _CREATED_AT,
            "updated_at": _CREATED_AT,
            "cloud": cloud,
            "customer_id": customer,
        }

    agent_doc = common(agent_id, "agent", "draft")
    agent_doc.update(
        domain_id=domain_id,
        classification="internal",
        display_name="North Star Assistant",
        description="Synthetic claims-correspondence assistant for the governance north-star demo.",
        agent_kind="assistant",
        platform="foundry",
        source_id=SOURCE_ID,
        external_agent_id=f"ext-{AGENT_SLUG}",
        current_version_id=version_id,
        residency_region=REGIONS[cloud],
        tags=["north-star", "synthetic"],
        capabilities=["claims.reply"],
        environment="development",
    )
    version_doc = common(version_id, "agent_version", "draft")
    version_doc.update(
        domain_id=domain_id,
        agent_id=agent_id,
        version_label=f"v{_SEMVER}",
        semver=_SEMVER,
        config_hash="sha256:" + _digest(version_id),
        tags=["north-star", "synthetic"],
        capabilities=["claims.reply"],
    )
    asset_doc = common(asset_id, "grounding_source", "active")
    asset_doc.update(
        domain_id=domain_id,
        display_name="North Star Claims Store",
        asset_kind="database",
        source_id="sandbox-database",
        classification="confidential",
        contains_personal_data=True,
        sensitivity_categories=["pii"],
        residency_geography="united_states",
        tags=["north-star", "synthetic"],
        environment="development",
    )

    rules: list[Doc] = [
        {
            "rule_id": "no-ssn-or-email-in-prompts",
            "kind": "content_rule",
            "severity": "high",
            "applies_to": {"entity_ids": [agent_id]},
            "params": {
                "detected_categories": list(_CONTENT_RULE_CATEGORIES),
                "min_count": 1,
                "parts": list(_CAPTURE_PARTS),
                "window_minutes": 60,
            },
        },
        {
            "rule_id": "pii-needs-approved-agent-version",
            "kind": "data_sensitivity_access",
            "severity": "high",
            "applies_to": {"entity_ids": [agent_id]},
            "params": {
                "sensitivity_categories": ["pii"],
                "access": "read_or_write",
                "allowed_when": "agent_version_approved",
            },
        },
    ]
    policy_create: Doc = {
        "policy_id": POLICY_ID,
        "display_name": "North Star: PII in prompts",
        "mode": "audit",
        "severity": "high",
        "rules": rules,
    }
    canonical_rules = json.dumps(rules, sort_keys=True, separators=(",", ":"))
    policy_definition = _dump(
        PolicyDefinition.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "policy_id": POLICY_ID,
                "policy_version": 1,
                "cloud": cloud,
                "customer_id": customer,
                "domain_id": domain_id,
                "display_name": policy_create["display_name"],
                "status": "draft",
                "mode": "audit",
                "severity": "high",
                "rules": rules,
                "content_sha256": "sha256:" + _digest(canonical_rules),
                "created_by": f"{cloud}:{customer}:entra:principal:p-" + _digest("north-star"),
                "created_at": _CREATED_AT,
            }
        )
    )

    capture = _dump(
        CapturePolicy.model_validate(
            {
                "schema_version": "1.0.0",
                "capture_policy_id": CAPTURE_POLICY_ID,
                "version": 1,
                "display_name": "North Star synthetic demo capture",
                "cloud": cloud,
                "customer_id": customer,
                "domain_id": domain_id,
                "source_ids": [SOURCE_ID],
                "parts": list(_CAPTURE_PARTS),
                "detector_set_version": DEFAULT_SET_VERSION,
                "redaction_mode": "redact_all_detections",
                "kept_categories": [],
                "sampling": {"rate": 1.0, "max_per_minute": 600},
                "max_part_chars": 8192,
                "retention_class": _RETENTION_CLASS,
                "retention_days": 7,
                "state": "proposed",
            }
        )
    )
    if capture["state"] != "proposed":  # pragma: no cover - guards a future model default change
        raise AssertionError("the north-star capture policy must be built proposed")

    channel = _dump(
        NotificationChannel.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "channel_id": CHANNEL_ID,
                "cloud": cloud,
                "customer_id": customer,
                "domain_id": domain_id,
                "display_name": "North Star local sink",
                "kind": "webhook",
                "allowed_host": SINK_SERVICE,
                "local_sink": True,
                "local_sink_url": sink_url(),
                "enabled": True,
            }
        )
    )
    subscription = _dump(
        NotificationSubscription.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "subscription_id": SUBSCRIPTION_ID,
                "cloud": cloud,
                "customer_id": customer,
                "domain_id": domain_id,
                "channel_id": CHANNEL_ID,
                "event_classes": ["policy_violation_opened"],
                "audience_roles": ["domain_steward"],
                "min_severity": "low",
                "enabled": True,
            }
        )
    )

    # Resource ids are SYNTHETIC: a subscription GUID derived from a label, nothing resolves it.
    subscription_guid = _guid("north-star-subscription")
    storage_id = (
        "/subscriptions/"
        + subscription_guid
        + "/resourceGroups/ns-north-star-local/providers/Microsoft.Storage/storageAccounts/"
        + "nsnorthstarlocal"
    )
    notifications_setting = _dump(
        SystemSetting.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "setting_key": "notifications",
                "enabled": True,
                "notifications": {"egress_allowed_hosts": [SINK_SERVICE]},
            }
        )
    )
    capture_setting = _dump(
        SystemSetting.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "setting_key": "interaction_capture",
                "enabled": True,
                "interaction_capture": {
                    "kek_provider": "local_development",
                    "kek_uri": None,
                    "content_storage_account_resource_id": storage_id,
                    "content_container": CONTENT_CONTAINER,
                    "credential": {
                        "kind": "managed_identity",
                        "managed_identity_client_id": _guid("north-star-identity"),
                    },
                },
            }
        )
    )

    # ``kek_uri`` is required-but-nullable in the contract; ``exclude_none`` dropped it.
    capture_setting["interaction_capture"]["kek_uri"] = None

    return NorthStarWorld(
        cloud=cloud,
        customer=customer,
        domain_id=domain_id,
        agent_id=agent_id,
        agent_version_id=version_id,
        asset_id=asset_id,
        agent=_dump(agent.Agent.model_validate(agent_doc)),
        agent_version=_dump(agent_version.AgentVersion.model_validate(version_doc)),
        data_asset=_dump(grounding_source.GroundingSource.model_validate(asset_doc)),
        policy_create=policy_create,
        policy_definition=policy_definition,
        capture_policy=capture,
        channel=channel,
        subscription=subscription,
        notifications_setting=notifications_setting,
        interaction_capture_setting=capture_setting,
        ids={
            "domain": domain_id,
            "agent": agent_id,
            "agent_version": version_id,
            "data_asset": asset_id,
            "policy": POLICY_ID,
            "capture_policy": CAPTURE_POLICY_ID,
            "channel": CHANNEL_ID,
            "subscription": SUBSCRIPTION_ID,
            "sink_url": sink_url(),
            "source": SOURCE_ID,
        },
    )


def dump_world(world: NorthStarWorld) -> str:
    """The world as canonical JSON text (sorted keys): the byte-identity the tests compare."""
    payload = {
        "agent": world.agent,
        "agent_version": world.agent_version,
        "data_asset": world.data_asset,
        "policy_create": world.policy_create,
        "policy_definition": world.policy_definition,
        "capture_policy": world.capture_policy,
        "channel": world.channel,
        "subscription": world.subscription,
        "notifications_setting": world.notifications_setting,
        "interaction_capture_setting": world.interaction_capture_setting,
        "ids": world.ids,
    }
    return json.dumps(payload, sort_keys=True, indent=2) + "\n"
