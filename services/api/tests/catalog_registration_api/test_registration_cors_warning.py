"""PRP-76: a cross-origin browser can read the catalog save warning header.

Browsers hide response headers that CORS does not expose, so without this the registration
form would report plain success when a revision write failed (item 5 review blocker).
"""

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient
from neurosphere_api.catalog.dependencies import WARNING_HEADER
from neurosphere_api.runtime.cors import EXPOSED_HEADERS, install_cors
from neurosphere_api.runtime.settings import CorsSettings

ORIGIN = "https://ui.example.test"


def test_the_warning_header_is_in_the_exposed_list() -> None:
    assert WARNING_HEADER in EXPOSED_HEADERS


def test_a_cross_origin_response_exposes_the_warning_header() -> None:
    app = FastAPI()

    @app.post("/save")
    def save(response: Response) -> dict[str, bool]:
        response.headers[WARNING_HEADER] = "revision_write_failed"
        return {"saved": True}

    installed = install_cors(app, CorsSettings(allowed_origins=(ORIGIN,)))
    assert installed is True

    reply = TestClient(app).post("/save", headers={"Origin": ORIGIN})

    assert reply.status_code == 200
    assert reply.headers[WARNING_HEADER] == "revision_write_failed"
    exposed = {h.strip().lower() for h in reply.headers["access-control-expose-headers"].split(",")}
    assert WARNING_HEADER.lower() in exposed
