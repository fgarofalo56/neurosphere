"""PRP-112 item 3 and criterion 9: the governance fragment template renders only validated names.

Every variant is rendered and parsed as XML. The policy text relies only on facts in
``ENFORCEMENT-VERIFICATION.md`` (Microsoft Learn, 2026-12-17): ``choose`` / ``when``,
``return-response`` with a fixed body, ``context.Request.MatchedParameters`` and
``Body.As<JObject>(preserveContent: true)``.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest
from neurosphere_connector_apim_gateway.policies import render_api_policy
from neurosphere_connector_apim_gateway.policies.governance import (
    GOV_TEMPLATE_NAMES,
    MAX_ALLOWED_DEPLOYMENTS,
    load_gov_template,
    render_model_allow_fragment,
)
from neurosphere_connector_apim_gateway.policy_xml import (
    gov_includes,
    with_gov_include,
    without_gov_include,
)
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.governance.enforcement.gateway import GatewayEnforcementPlan
from pydantic import ValidationError

_PLACEHOLDER = re.compile(r"\[\[([a-z_]+)\]\]")


def _xml(text: str) -> ET.Element:
    return ET.fromstring(text)  # noqa: S314 - our own rendered text


def test_a_policy_with_a_dtd_is_refused_unparsed() -> None:
    doc = '<!DOCTYPE policies [<!ENTITY x "y">]><policies><inbound><base /></inbound></policies>'
    with pytest.raises(InvalidSchemaError) as exc:
        gov_includes(doc)
    assert exc.value.reason == "policy_unreadable"


VARIANTS = [
    ["chat-prod"],
    ["chat-prod", "gpt-4o-prod"],
    ["a.b_c-d", "Z9"],
    [f"d{i:02d}" for i in range(MAX_ALLOWED_DEPLOYMENTS)],
]


def test_template_has_one_known_placeholder() -> None:
    assert GOV_TEMPLATE_NAMES == ("gov-model-allow.xml",)
    assert set(_PLACEHOLDER.findall(load_gov_template("gov-model-allow.xml"))) == {
        "allowed_deployments"
    }
    with pytest.raises(ValueError, match="unknown"):
        load_gov_template("../connector.py")


@pytest.mark.parametrize("names", VARIANTS)
def test_every_variant_parses_and_lists_exactly_the_names(names: list[str]) -> None:
    xml = render_model_allow_fragment(names)
    root = _xml(xml)
    assert root.tag == "fragment"
    when = root.find("choose/when")
    assert when is not None
    condition = when.attrib["condition"]
    assert re.findall(r'"([^"]+)"', condition.split("new string[] {")[1].split("}")[0]) == sorted(
        names
    )
    assert "preserveContent: true" in condition
    assert 'MatchedParameters.ContainsKey("deployment-id")' in condition
    response = when.find("return-response")
    assert response is not None
    status = response.find("set-status")
    assert status is not None and status.attrib["code"] == "403"
    body = response.find("set-body")
    assert body is not None and body.text is not None and not body.text.startswith("@")
    assert not _PLACEHOLDER.search(xml)


@pytest.mark.parametrize(
    "bad",
    [
        'x", "y',
        "x' + '",
        "x\\u0022",
        "x y",
        "x</when>",
        "x&amp;",
        "{{secret}}",
        "-leading",
        "a" * 65,
        "",
    ],
)
def test_unsafe_names_never_render(bad: str) -> None:
    with pytest.raises(ValueError):
        render_model_allow_fragment([bad])


def test_empty_and_oversized_lists_are_refused() -> None:
    with pytest.raises(ValueError):
        render_model_allow_fragment([])
    with pytest.raises(ValueError):
        render_model_allow_fragment([f"d{i}" for i in range(MAX_ALLOWED_DEPLOYMENTS + 1)])


def test_the_plan_model_refuses_unsafe_names_before_rendering() -> None:
    with pytest.raises(ValidationError):
        GatewayEnforcementPlan.model_validate(
            {
                "binding_id": "b-" + "0" * 32,
                "binding_target": "commercial:c:neurosphere:enforcement_binding:b",
                "policy_id": "p",
                "policy_version": 1,
                "gateway_id": "gw-" + "0" * 32,
                "stage": "apply",
                "rollout": "canary",
                "products": [{"grant_id": "commercial:c:neurosphere:grant:g", "apply_record": "a"}],
                "allowed_deployments": ['chat" || true || "'],
            }
        )


@pytest.mark.parametrize("access_xml", [render_api_policy(["ns-grant-g1-12345678"])])
def test_include_edits_parse_and_are_idempotent(access_xml: str) -> None:
    fragment = "ns-gov-0123456789ab"
    added = with_gov_include(access_xml, fragment)
    _xml(added)
    assert gov_includes(added) == [fragment]
    assert with_gov_include(added, fragment) == added
    section = _xml(added).find("inbound")
    assert section is not None
    assert [c.tag for c in section][:2] == ["base", "include-fragment"]
    removed = without_gov_include(added, fragment)
    assert gov_includes(removed) == []
    assert without_gov_include(removed, fragment) == removed


def test_include_helpers_refuse_non_governance_ids() -> None:
    xml = render_api_policy(["ns-grant-g1-12345678"])
    with pytest.raises(ValueError):
        with_gov_include(xml, "ns-grant-g1-12345678")
    with pytest.raises(ValueError):
        without_gov_include(xml, 'ns-gov-x" /><evil')
