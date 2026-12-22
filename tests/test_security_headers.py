"""Cabeceras de seguridad en todas las respuestas, sin romper lo que ya mandaba la interfaz.

F9 de la revisión de 2026-10-31.
"""
from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from emuwarez_uploadrr.web import app as app_modulo
from emuwarez_uploadrr.web.security_headers import CSP, SecurityHeaders


def _assert_secure(resp):
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "same-origin"
    assert resp.headers["content-security-policy"] == CSP


def test_csp_closes_what_the_app_does_not_use():
    assert "default-src 'self'" in CSP
    assert "img-src 'self' https: data:" in CSP
    assert "frame-ancestors 'none'" in CSP
    assert "object-src 'none'" in CSP
    assert "unsafe-eval" not in CSP and "script-src" not in CSP  # los scripts caen en default-src 'self'


def test_every_api_response_has_the_headers(client, auth_headers):
    _assert_secure(client.get("/api/health"))
    _assert_secure(client.get("/api/auth/me", headers=auth_headers))
    _assert_secure(client.get("/api/auth/me"))        # un 401
    _assert_secure(client.get("/api/no-existe"))      # un 404


def test_api_docs_are_off_by_default_and_the_paths_keep_the_csp(client):
    """Swagger UI and ReDoc load CDN scripts on the origin that holds the session token."""
    for ruta in ("/api/docs", "/api/redoc", "/api/openapi.json"):
        resp = client.get(ruta)
        assert resp.status_code == 404
        _assert_secure(resp)


def test_swagger_and_redoc_skip_csp_but_keep_the_rest_when_enabled(isolated_db, monkeypatch):
    monkeypatch.setenv("EMUWARR_API_DOCS", "1")
    client = TestClient(app_modulo.create_app())
    for ruta in ("/api/docs", "/api/redoc"):
        resp = client.get(ruta)
        assert resp.status_code == 200
        assert "content-security-policy" not in resp.headers
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["referrer-policy"] == "same-origin"
    assert "content-security-policy" in client.get("/api/openapi.json").headers


def test_ui_and_icons_have_them_and_icon_cors_stays(isolated_db, monkeypatch):
    dist = isolated_db / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>x</title>")
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(app_modulo, "_FRONTEND_DIST", dist)
    cliente = TestClient(app_modulo.create_app())

    pagina = cliente.get("/")
    _assert_secure(pagina)
    assert "no-store" in pagina.headers["cache-control"]

    icono = cliente.get("/favicon.svg")
    _assert_secure(icono)
    assert icono.headers["access-control-allow-origin"] == "*"

    _assert_secure(cliente.get("/assets/app.js"))


def test_hashed_assets_cache_for_a_year_and_the_ui_does_not(isolated_db, monkeypatch):
    dist = isolated_db / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>x</title>")
    (dist / "assets" / "index-DQ59stnM.js").write_text("console.log(1)")
    monkeypatch.setattr(app_modulo, "_FRONTEND_DIST", dist)
    cliente = TestClient(app_modulo.create_app())

    js = cliente.get("/assets/index-DQ59stnM.js")
    assert js.status_code == 200
    assert js.headers["cache-control"] == "public, max-age=31536000, immutable"
    # Una revalidación (304) dice lo mismo; lo que no existe no se cachea.
    otra = cliente.get("/assets/index-DQ59stnM.js", headers={"if-none-match": js.headers["etag"]})
    assert otra.status_code == 304
    assert otra.headers["cache-control"] == "public, max-age=31536000, immutable"
    falta = cliente.get("/assets/no-existe.js")
    assert falta.status_code == 404
    assert "immutable" not in falta.headers.get("cache-control", "")
    # index.html, que apunta a los nombres con hash, se revalida siempre.
    assert "no-store" in cliente.get("/").headers["cache-control"]


def _run(app, scope):
    mensajes = []

    async def recibir():
        return {"type": "http.request"}

    async def enviar(m):
        mensajes.append(m)

    asyncio.run(app(scope, recibir, enviar))
    return mensajes


def test_route_headers_are_kept_and_the_body_passes_whole():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"Referrer-Policy", b"no-referrer"), (b"content-type", b"text/event-stream")]})
        await send({"type": "http.response.body", "body": b"data: 1\n\n", "more_body": True})
        await send({"type": "http.response.body", "body": b"data: 2\n\n"})

    mensajes = _run(SecurityHeaders(app), {"type": "http", "path": "/api/eventos"})

    cabeceras = dict(mensajes[0]["headers"])
    assert cabeceras[b"Referrer-Policy"] == b"no-referrer"
    assert b"referrer-policy" not in cabeceras
    assert cabeceras[b"x-content-type-options"] == b"nosniff"
    assert [m.get("body") for m in mensajes[1:]] == [b"data: 1\n\n", b"data: 2\n\n"]


def test_non_http_passes_untouched():
    visto = []

    async def app(scope, receive, send):
        visto.append(scope["type"])

    _run(SecurityHeaders(app), {"type": "lifespan"})
    assert visto == ["lifespan"]
