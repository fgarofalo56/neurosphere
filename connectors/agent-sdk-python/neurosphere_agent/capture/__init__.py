"""Opt-in interaction capture (PRP-111).

Off by default. One explicit call per interaction sends the parts you pass, and only when both
sides agree: the application opts in (``configure`` or ``NS_AGENT_CAPTURE_ENABLED=true``) and the
server says an approved capture policy covers the source and domain::

    from neurosphere_agent.capture import CaptureOptions, capture_interaction, configure

    configure(CaptureOptions(enabled=True, domain_id="<canonical domain id>"))
    outcome = capture_interaction(event_id, prompt=question, response=answer)

Credentials are replaced with typed placeholders before anything leaves the process; the server
applies the full redaction policy. A call never raises into the agent, and content never appears
in an outcome, a counter or a log.
"""

from __future__ import annotations

from neurosphere_agent.capture.counters import capture_counters
from neurosphere_agent.capture.interaction import capture_interaction
from neurosphere_agent.capture.options import ALL_PARTS, CaptureOptions, configure
from neurosphere_agent.capture.outcome import CaptureOutcome, CaptureReason

__all__ = [
    "ALL_PARTS",
    "CaptureOptions",
    "CaptureOutcome",
    "CaptureReason",
    "capture_counters",
    "capture_interaction",
    "configure",
]
