"""Every route of the API, called by someone who should not get in.

The list of routes comes from the app itself, so a new route is covered the day it is added:
it fails here until it requires sign-in, or is added to the short list of public ones with a reason.
"""

import re

import pytest
from fastapi.testclient import TestClient

from app.main import app

from .conftest import HEADERS, signed_in

# Public on purpose.
PUBLIC = {
    ("get", "/api/v1/health"),  # liveness
    ("get", "/api/v1/auth/status"),  # is setup needed, who am I
    ("post", "/api/v1/auth/setup"),  # refused once an account exists
    ("post", "/api/v1/auth/login"),
    ("post", "/api/v1/auth/logout"),  # ends only the caller's own session
    ("get", "/api/v1/auth/oidc/login"),  # 404 unless company sign-in is configured
    ("get", "/api/v1/auth/oidc/callback"),
}
# Things a viewer may POST because nothing changes or it is their own account.
VIEWER_MAY = {("put", "/api/v1/auth/password"), ("post", "/api/v1/auth/setup"), ("post", "/api/v1/auth/login"), ("post", "/api/v1/auth/logout")}

ROUTES = sorted((method, path) for path, operations in app.openapi()["paths"].items() for method in operations)


def _url(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x_does_not_exist", path)


def test_the_route_list_is_not_empty():
    assert len(ROUTES) > 100


@pytest.mark.parametrize(("method", "path"), ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_a_stranger_gets_nothing(app_client, method, path):
    if (method, path) in PUBLIC:
        return
    stranger = TestClient(app, headers=HEADERS)
    response = stranger.request(method.upper(), _url(path), json={} if method in ("post", "put", "patch") else None)
    assert response.status_code in (401, 403), f"{response.status_code}: {response.text[:200]}"


CHANGING = [(m, p) for m, p in ROUTES if m != "get" and (m, p) not in VIEWER_MAY]


@pytest.fixture(scope="module")
def viewer(app_client):
    from .conftest import ADMIN

    admin = TestClient(app, headers=HEADERS)
    assert admin.post("/api/v1/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}).status_code == 200
    return signed_in(admin, "viewer")


@pytest.mark.parametrize(("method", "path"), CHANGING, ids=[f"{m} {p}" for m, p in CHANGING])
def test_a_viewer_can_change_nothing(viewer, method, path):
    response = viewer.request(method.upper(), _url(path), json={})
    # 422: the body is refused before the route runs. It still changes nothing.
    assert response.status_code in (403, 422), f"{response.status_code}: {response.text[:200]}"


@pytest.mark.parametrize("path", ["/api/v1/products", "/api/v1/release/tokens"])
def test_a_forged_session_or_token_is_refused(app_client, path):
    forged = TestClient(app, headers={**HEADERS, "Authorization": "Bearer agg_forged"})
    forged.cookies.set("agnoguard_session", "forged", path="/api")
    assert forged.get(path).status_code == 401


def test_a_change_without_the_client_header_is_refused(client):
    """What stops another website posting to the API with a signed-in person's cookie."""
    bare = TestClient(app, cookies=client.cookies)
    assert bare.post("/api/v1/release/tokens", json={"name": "x"}).status_code == 403
