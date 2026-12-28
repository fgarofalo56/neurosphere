"""PRP-95 criterion 9: the reference Collector configs parse, are wired and hold no literal."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CONFIGS = ROOT / "infra/observability/collector"
EXPORTERS = {
    "aws": {"traces": ["awsxray"], "metrics": ["awsemf"]},
    "gcp": {"traces": ["googlecloud"], "metrics": ["googlecloud"]},
    "onprem": {"traces": ["otlp_http"], "metrics": ["otlp_http"]},
}
_FORBIDDEN = re.compile(
    r"AKIA[0-9A-Z]{16}|arn:aws|\b\d{12}\b|projects/[a-z0-9-]+|bearer |-----BEGIN"
    r"|(key|token|secret|password)\s*:\s*[^\s$]",
    re.IGNORECASE,
)


def problems(text: str, expected: dict[str, list[str]]) -> list[str]:
    """What is wrong with one config; empty when it is usable."""
    found = [f"literal: {m.group(0)!r}" for m in _FORBIDDEN.finditer(text)]
    doc: dict[str, Any] = yaml.safe_load(text)
    pipelines = doc["service"]["pipelines"]
    for signal, exporters in expected.items():
        pipeline = pipelines.get(signal)
        if pipeline is None:
            found.append(f"no {signal} pipeline")
            continue
        if pipeline["exporters"] != exporters:
            found.append(f"{signal} exporters are {pipeline['exporters']}")
        for section in ("receivers", "processors", "exporters"):
            found.extend(
                f"{signal} uses undefined {name}"
                for name in pipeline[section]
                if name not in doc[section]
            )
    return found


def _image_tag() -> str:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    match = re.search(r"image: (otel/opentelemetry-collector-contrib:[\d.]+)", compose)
    assert match
    return match.group(1)


@pytest.mark.parametrize("target", EXPORTERS)
def test_reference_config(target: str) -> None:
    text = (CONFIGS / f"{target}.yaml").read_text(encoding="utf-8")
    assert problems(text, EXPORTERS[target]) == []
    assert _image_tag() in text
    assert "verified 2026-" in text


@pytest.mark.parametrize(
    "edit",
    [
        ("region: ${env:AWS_REGION}", "role_arn: arn:aws:iam::123456789012:role/x"),
        ("exporters: [awsemf]", "exporters: [awsxray]"),
        ("    traces:\n", "    logs:\n"),
    ],
)
def test_the_check_fails_a_broken_config(edit: tuple[str, str]) -> None:
    text = (CONFIGS / "aws.yaml").read_text(encoding="utf-8")
    broken = text.replace(edit[0], edit[1], 1)
    assert broken != text
    assert problems(broken, EXPORTERS["aws"])
