"""Tests for the FastAPI web backend — Phase 2 base + Phase 3 auth integration.

Run with:
    .venv/bin/pytest -q
    # or a specific file:
    .venv/bin/pytest tests/test_web_app.py -v
"""
from __future__ import annotations


import pytest
from fastapi.testclient import TestClient



# conftest.py supplies `client` and `auth_headers` via shared fixtures.
# The `isolated_db` autouse fixture ensures each test uses a fresh temp DB.


# ---------------------------------------------------------------------------
# Health — public, no auth
# ---------------------------------------------------------------------------

def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "eMuwarr"
    assert "version" in data
    assert "database" in data
    assert "initialized" in data


def test_api_runtime_ya_no_existe(client, auth_headers):
    """Era público y enseñaba la ruta de la base y el texto crudo del error."""
    assert client.get("/api/runtime").status_code == 404
    assert client.get("/api/runtime", headers=auth_headers).status_code == 404


# ---------------------------------------------------------------------------
# Setup status — public, no auth
# ---------------------------------------------------------------------------

def test_setup_status_endpoint(client):
    response = client.get("/api/setup/status")
    assert response.status_code == 200
    data = response.json()
    assert "initialized" in data
    assert isinstance(data["initialized"], bool)
    assert "radarr_instances" in data
    assert "sonarr_instances" in data


# ---------------------------------------------------------------------------
# Protected endpoints — return 401 without token
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "/api/dashboard/summary",
    "/api/dashboard/activity",
    "/api/instances",
    "/api/library",
    "/api/missing",
    "/api/requests",
    "/api/uploads",
    "/api/logs",
    "/api/auth/me",
])
def test_protected_endpoints_require_auth(client, path):
    response = client.get(path)
    assert response.status_code == 401


# The only /api routes that answer without a session. Each one guards itself: the setup wizard's first steps and the
# login, health, and the home-screen widget with its own key (/mcp is outside /api, with its own tokens).
PUBLIC_API_ROUTES = {
    ("GET", "/api/health"),
    ("GET", "/api/setup/status"),
    ("POST", "/api/setup/admin"),
    ("POST", "/api/auth/login"),
    ("GET", "/api/widget"),
}


def test_every_api_route_requires_a_session_except_the_public_ones(client, admin_token):
    """Walk every route the app serves: a new endpoint that forgets require_auth fails here, not in production."""
    import re

    routes = {(method.upper(), path) for path, operations in client.app.openapi()["paths"].items()
              for method in operations if path.startswith("/api/")}
    assert len(routes) > 100, "the route walk found too few routes"
    assert PUBLIC_API_ROUTES <= routes, "a public route in the list no longer exists"
    open_routes = []
    for method, path in sorted(routes - PUBLIC_API_ROUTES):
        status = client.request(method, re.sub(r"\{[^}]+\}", "1", path)).status_code
        if status != 401:
            open_routes.append(f"{method} {path} -> {status}")
    assert not open_routes, "Routes that answer without a session:\n  " + "\n  ".join(open_routes)


# Phase 4+5B+6A: these are now real endpoints (no longer placeholders)
@pytest.mark.parametrize("path", [
    "/api/dashboard/summary",
    "/api/dashboard/activity",
    "/api/instances",
    "/api/library",
    "/api/missing",
    "/api/requests",
    "/api/uploads",
])
def test_real_endpoints_return_200_with_auth(client, auth_headers, path):
    response = client.get(path, headers=auth_headers)
    assert response.status_code == 200


def test_logs_endpoint_returns_captured_records(client, auth_headers):
    # /api/logs is now a real endpoint backed by the in-memory capture buffer.
    response = client.get("/api/logs?limit=50", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert "items" in data and isinstance(data["items"], list)


# ---------------------------------------------------------------------------
# OpenAPI schema — public, no auth, only with EMUWARR_API_DOCS=1
# ---------------------------------------------------------------------------

def test_openapi_schema(isolated_db, monkeypatch):
    from emuwarez_uploadrr.web.app import create_app
    monkeypatch.setenv("EMUWARR_API_DOCS", "1")
    response = TestClient(create_app()).get("/api/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "eMuwarr"


# ---------------------------------------------------------------------------
# Phase 5A — static serving (backend works without frontend/dist)
# ---------------------------------------------------------------------------

def test_health_works_without_frontend_dist(isolated_db):
    """create_app() must not fail if frontend/dist does not exist."""
    import os
    from emuwarez_uploadrr.web.app import create_app as _create_app
    # Create app without touching FRONTEND_DIST — it may or may not exist
    app = _create_app()
    os.environ["CONFIG_DIR"] = str(isolated_db)
    c = TestClient(app)
    resp = c.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
