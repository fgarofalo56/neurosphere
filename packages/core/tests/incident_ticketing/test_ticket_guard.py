"""PRP-133 AC "Content and secret guard": PRP-101 detectors, fail closed, no echo.

Every sensitive value is generated at run time (no literal secret in the repository).
"""

from __future__ import annotations

import logging

import pytest
from neurosphere_core.classification import Match
from neurosphere_core.incidents.ticketing import (
    DETECTOR_ERROR,
    TICKET_BODY_REJECTED,
    TicketBodyGuard,
    TicketBodyRejectedError,
    build_ticket_plan,
)

from .ticket_world import (
    DEEP_LINK,
    HOST,
    KEY,
    REPOSITORY,
    REQUESTER,
    only_agent_a,
    open_incident,
    with_title,
)


def _card() -> str:
    # A Luhn-valid test card number, assembled so no literal appears in the source.
    return " ".join(["4111", *(["1111"] * 3)])


def _connection_string() -> str:
    return "Account" + "Key=" + ("Q" * 30) + "z9" + "=="


def _private_key() -> str:
    dashes = "-" * 5
    label = " ".join(("PRIVATE", "KEY"))
    begin, end = "BEG" + "IN", "E" + "ND"
    return f"{dashes}{begin} {label}{dashes}\nMIIB{'A' * 60}\n{dashes}{end} {label}{dashes}"


def _github_token() -> str:
    return "gh" + "p_" + "A1b2C3d4" * 4


SECRETS = [
    ("payment_card", _card),
    ("connection_string", _connection_string),
    ("private_key", _private_key),
    ("token", _github_token),
]


@pytest.mark.parametrize(("label", "make"), SECRETS)
async def test_secret_in_rule_name_refuses_the_draft_without_echo(
    label: str, make, caplog: pytest.LogCaptureFixture
) -> None:
    _, stored = await open_incident()
    secret = make()
    caplog.set_level(logging.DEBUG)
    with pytest.raises(TicketBodyRejectedError) as caught:
        await build_ticket_plan(
            stored,
            rule_name=f"Rule {secret}",
            visible=only_agent_a,
            deep_link=DEEP_LINK,
            requester_id=REQUESTER,
            idempotency_key=KEY,
            host=HOST,
            repository=REPOSITORY,
        )
    error = caught.value
    assert error.reason == TICKET_BODY_REJECTED
    assert [i.pointer for i in error.errors or ()] == ["/alert_rule/name"]
    assert all(code.endswith("_detected") for code in error.codes), label
    rendered = repr(error) + str(error) + repr(error.errors) + caplog.text
    rendered += error.to_problem_details("corr-1").model_dump_json()
    assert secret not in rendered
    for fragment in (secret[:12], secret[-12:]):
        assert fragment not in rendered


async def test_secret_in_incident_title_refuses_the_draft() -> None:
    _, stored = await open_incident()
    secret = _connection_string()
    with pytest.raises(TicketBodyRejectedError) as caught:
        await build_ticket_plan(
            with_title(stored, f"Alert {secret}"),
            rule_name="Critical violations",
            visible=only_agent_a,
            deep_link=DEEP_LINK,
            requester_id=REQUESTER,
            idempotency_key=KEY,
            host=HOST,
            repository=REPOSITORY,
        )
    assert [i.pointer for i in caught.value.errors or ()] == ["/incident/title"]
    assert secret not in str(caught.value.to_problem_details("c").model_dump())


class _Broken:
    detector_id = "broken"
    version = "1.0.0"
    kinds = frozenset({"opaque_secret"})
    always_redact = True

    def find(self, text: str) -> tuple[Match, ...]:
        raise RuntimeError(text)


def test_a_detector_that_raises_refuses_fail_closed() -> None:
    with pytest.raises(TicketBodyRejectedError) as caught:
        TicketBodyGuard([_Broken()]).check({"/body": "plain text"})
    assert caught.value.codes == (DETECTOR_ERROR,)
    assert "plain text" not in repr(caught.value.errors)


def test_clean_text_and_ids_pass() -> None:
    TicketBodyGuard().check(
        {
            "/title": "[NeuroSphere] high incident inc-1",
            "/body": "nsticket" + "ab" * 16 + "\ncommercial:acme:foundry:agent:triage-bot\n",
            "/none": None,
        }
    )
