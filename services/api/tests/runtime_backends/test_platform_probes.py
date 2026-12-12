"""PRP-87 item 7: environment probes come from the platform; Azure is unchanged."""

from __future__ import annotations

import pytest
from neurosphere_api.health.probes import probes_for_platform, probes_from_env
from neurosphere_core.platform import DeploymentTarget

_ENVS = (
    {},
    {"NS_ENV": "local"},
    {"NS_ENV": "production"},
    {
        "NS_ENV": "production",
        "NS_PROBE_COSMOS_URL": "https://c.example/",
        "NS_PROBE_EVENTHUBS_HOSTPORT": "eh.example:5671",
        "NS_PROBE_BLOB_HOSTPORT": "blob.example:443",
        "NS_PROBE_TIMEOUT_SECONDS": "3",
    },
)


def _shape(probes: tuple[object, ...]) -> list[tuple[str, str, str]]:
    return [(type(p).__name__, getattr(p, "name", ""), repr(vars(p))) for p in probes]


@pytest.mark.parametrize("env", _ENVS)
def test_azure_probes_are_exactly_probes_from_env(env: dict[str, str]) -> None:
    assert _shape(probes_for_platform(DeploymentTarget.AZURE, env)) == _shape(probes_from_env(env))
    assert len(probes_for_platform(DeploymentTarget.AZURE, env)) == 3


@pytest.mark.parametrize(
    "platform", [DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES]
)
@pytest.mark.parametrize("env", _ENVS)
def test_other_platforms_build_no_azure_probe(
    platform: DeploymentTarget, env: dict[str, str]
) -> None:
    assert probes_for_platform(platform, env) == ()
