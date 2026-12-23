"""Request bodies have a maximum size (web/body_limit.py)."""
from __future__ import annotations

import logging

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.web import body_limit

_LOGIN = "/api/auth/login"
_JSON = {"Content-Type": "application/json"}


@pytest.fixture
def small_limit(monkeypatch):
    monkeypatch.setattr(body_limit, "MAX_BODY_BYTES", 1024 ** 2)
    return 1024 ** 2


def _chunks(total: int, size: int = 64 * 1024):
    for _ in range(total // size):
        yield b" " * size


def _checked(monkeypatch) -> list[str]:
    from emuwarez_uploadrr.web.services import auth_service
    names: list[str] = []
    original = auth_service.authenticate
    monkeypatch.setattr(auth_service, "authenticate",
                        lambda conn, name, password: names.append(name) or original(conn, name, password))
    return names


@pytest.mark.parametrize("chunked", [False, True])
def test_a_body_over_the_limit_is_refused(client, small_limit, monkeypatch, caplog, chunked):
    checked = _checked(monkeypatch)
    content = _chunks(2 * small_limit) if chunked else b" " * (small_limit + 1)
    with caplog.at_level(logging.WARNING, logger="emuwarez.request"):
        resp = client.post(_LOGIN, content=content, headers=_JSON)
    assert (resp.status_code, resp.json()["detail"]) == (413, "La petición pasa de 1 MB")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert any("413" in r.getMessage() for r in caplog.records)
    assert checked == []


@pytest.mark.parametrize("chunked", [False, True])
def test_a_body_at_the_limit_reaches_the_route(client, small_limit, monkeypatch, chunked):
    checked = _checked(monkeypatch)
    body = b'{"username": "ana", "password": "x"}'
    body += b" " * (small_limit - len(body))
    resp = client.post(_LOGIN, content=iter([body]) if chunked else body, headers=_JSON)
    assert resp.status_code == 401 and checked == ["ana"]


@pytest.mark.parametrize("language, message", [("en", "The request is over 1 MB"), ("ca", "La petició passa de 1 MB")])
def test_the_message_is_translated(client, small_limit, language, message):
    set_language(language)
    try:
        assert client.post(_LOGIN, content=b" " * (small_limit + 1)).json()["detail"] == message
    finally:
        set_language("es")


@pytest.mark.parametrize("chunked", [False, True])
def test_uploading_a_backup_keeps_its_own_limit(client, auth_headers, small_limit, chunked):
    """It is streamed to disk after the login check: over this limit it is still read, and judged by its content."""
    content = _chunks(2 * small_limit) if chunked else b" " * (2 * small_limit)
    resp = client.post("/api/maintenance/backups/upload", content=content, headers=auth_headers)
    assert resp.status_code == 422


def test_the_largest_run_of_uploads_fits(client):
    """As many uploads as one run takes, each with several times the checks and naming fields of a usual one."""
    from emuwarez_uploadrr.services.batches import MAX_RUN_ITEMS
    run = {"elementos": [{"source_id": n, "checks": "x" * 6000} for n in range(MAX_RUN_ITEMS)]}
    assert client.post("/api/uploads/tanda", json=run).status_code == 401  # read whole, then the login check


def test_mcp_answers_a_large_request_itself(client, small_limit):
    declared = client.post("/mcp", content=b" " * (small_limit + 1), headers=_JSON)
    assert declared.status_code == client.post("/mcp", content=b"{}", headers=_JSON).status_code != 413
