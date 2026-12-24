"""The MCP server: `/mcp` over HTTP with per-client tokens, `emuwarr mcp` over stdio, and the read-only tools.

Off by default; only localhost (or an added host) may reach it; only an MCP token opens it, never a session or the
widget key; a token is stored as its hash, shown once, and dies with «Revocar», «Revocar todas» or a new password;
every tool answers, pages its lists, and no answer carries a key.
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import logging
import sqlite3

import pytest
from fastapi.testclient import TestClient

from emuwarez_uploadrr.database import connect, db, db_path, init_db
from emuwarez_uploadrr.services import mcp_tokens
from emuwarez_uploadrr.services.settings import clear_setting, set_setting
from emuwarez_uploadrr.web.mcp import http as mcp_http
from emuwarez_uploadrr.web.mcp import protocol, stdio, tools

ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
def local(client):
    """The same app, reached as http://localhost (TestClient's own host, testserver, is not allowed)."""
    return TestClient(client.app, base_url="http://localhost")


@pytest.fixture(autouse=True)
def _sin_limite():
    mcp_http.limiter._hits.clear()
    mcp_http.auth_failures._hits.clear()
    mcp_http.block_warnings._hits.clear()
    tools._last_start.clear()
    tools._my_uploads_running = False
    tools._my_uploads_last = None
    yield
    mcp_http.limiter._hits.clear()
    mcp_http.auth_failures._hits.clear()
    mcp_http.block_warnings._hits.clear()
    tools._last_start.clear()
    tools._my_uploads_running = False
    tools._my_uploads_last = None


def _activar(local, auth_headers, **extra):
    resp = local.put("/api/mcp", json={"enabled": True, **extra}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
def token(local, auth_headers):
    _activar(local, auth_headers)
    resp = local.post("/api/mcp/tokens", json={"name": "Claude Desktop", "scope": "read"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["secret"]


def _rpc(local, token, method, params=None, msg_id=1, headers=None):
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        body["params"] = params
    return local.post("/mcp", json=body, headers={**ACCEPT, "Authorization": f"Bearer {token}", **(headers or {})})


def _call(local, token, name, arguments=None):
    resp = _rpc(local, token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    if "structuredContent" in result:
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    return result


# ---------- off by default, hosts ----------

def test_apagado_por_defecto_no_existe(local, auth_headers):
    assert local.get("/api/mcp", headers=auth_headers).json()["enabled"] is False
    assert local.post("/mcp", json={}, headers=ACCEPT).status_code == 404


def test_un_host_que_no_es_local_se_rechaza_hasta_anadirlo(client, local, auth_headers, token):
    # TestClient's Host is «testserver».
    assert _rpc(client, token, "ping").status_code == 421
    _activar(local, auth_headers, allowed_hosts=["http://testserver/", "nas.lan:9494"])
    assert _rpc(client, token, "ping").status_code == 200
    estado = local.get("/api/mcp", headers=auth_headers).json()
    assert estado["allowed_hosts"] == ["testserver", "nas.lan:9494"]
    lan = TestClient(client.app, base_url="http://nas.lan:9494")
    assert _rpc(lan, token, "ping").status_code == 200
    otro_puerto = TestClient(client.app, base_url="http://nas.lan:8080")
    assert _rpc(otro_puerto, token, "ping").status_code == 421


def test_host_por_variable_de_entorno(client, token, monkeypatch):
    monkeypatch.setenv(mcp_tokens.ALLOWED_HOSTS_ENV, "testserver, otro")
    assert _rpc(client, token, "ping").status_code == 200


def test_un_origen_ajeno_se_rechaza(local, token):
    assert _rpc(local, token, "ping", headers={"Origin": "https://malicioso.example"}).status_code == 403
    assert _rpc(local, token, "ping", headers={"Origin": "http://localhost:5173"}).status_code == 200


def test_host_invalido_en_ajustes_es_422(local, auth_headers):
    resp = local.put("/api/mcp", json={"allowed_hosts": ["no vale/ruta con espacios"]}, headers=auth_headers)
    assert resp.status_code == 422


def test_normaliza_hosts():
    assert mcp_tokens.normalize_host("HTTPS://NAS.lan:9494/mcp") == "nas.lan:9494"
    assert mcp_tokens.normalize_host("192.168.1.20") == "192.168.1.20"
    assert mcp_tokens.normalize_host("[::1]:9494") == "[::1]:9494"
    assert mcp_tokens.normalize_host("") is None
    assert mcp_tokens.host_allowed("[::1]:9494", list(mcp_tokens.LOCAL_HOSTS))
    assert not mcp_tokens.host_allowed(None, list(mcp_tokens.LOCAL_HOSTS))


# ---------- tokens ----------

def test_sin_token_o_con_otro_es_401(local, auth_headers, token, admin_token):
    clave_widget = local.post("/api/widget/clave", headers=auth_headers).json()["clave"]
    for valor in (None, "emwmcp_incorrecto", admin_token, clave_widget, token[:-1]):
        cabeceras = {**ACCEPT, **({"Authorization": f"Bearer {valor}"} if valor else {})}
        resp = local.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=cabeceras)
        assert resp.status_code == 401, valor
        assert resp.headers["WWW-Authenticate"].startswith("Bearer")
    # The session cookie / token of the web UI doesn't open it either.
    assert local.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                      headers={**ACCEPT, "Cookie": f"token={admin_token}"}).status_code == 401


def test_el_token_se_guarda_como_hash_y_se_ensena_una_vez(local, auth_headers, token):
    assert token.startswith("emwmcp_")
    estado = local.get("/api/mcp", headers=auth_headers)
    assert token not in estado.text
    [fila] = estado.json()["tokens"]
    assert fila["name"] == "Claude Desktop" and fila["scope"] == "read" and fila["last_used_at"] is None
    with connect(db_path()) as conn:
        guardado = conn.execute("SELECT token_hash FROM mcp_tokens").fetchone()[0]
    assert token not in guardado and len(guardado) == 64
    _rpc(local, token, "ping")
    assert local.get("/api/mcp", headers=auth_headers).json()["tokens"][0]["last_used_at"]


def test_revocar_uno_y_todos(local, auth_headers, token):
    otro = local.post("/api/mcp/tokens", json={"name": "LM Studio"}, headers=auth_headers).json()
    assert _rpc(local, otro["secret"], "ping").status_code == 200
    resp = local.delete(f"/api/mcp/tokens/{otro['token']['id']}", headers=auth_headers)
    assert [t["name"] for t in resp.json()["tokens"]] == ["Claude Desktop"]
    assert _rpc(local, otro["secret"], "ping").status_code == 401
    assert local.delete(f"/api/mcp/tokens/{otro['token']['id']}", headers=auth_headers).status_code == 404
    assert local.delete("/api/mcp/tokens", headers=auth_headers).json()["tokens"] == []
    assert _rpc(local, token, "ping").status_code == 401


def test_cambiar_la_contrasena_revoca_los_tokens(local, auth_headers, token):
    resp = local.post("/api/auth/change-credentials", headers=auth_headers, json={
        "current_password": "TestPass1!secret", "new_password": "OtraClave2!segura"})
    assert resp.status_code == 200, resp.text
    assert _rpc(local, token, "ping").status_code == 401


def test_nombre_y_permiso_se_validan(local, auth_headers):
    for cuerpo in ({"name": "  "}, {"name": "x" * 61}, {"name": "ok", "scope": "upload"}):
        assert local.post("/api/mcp/tokens", json=cuerpo, headers=auth_headers).status_code == 422, cuerpo


def test_la_gestion_pide_sesion(local):
    assert local.get("/api/mcp").status_code == 401
    assert local.post("/api/mcp/tokens", json={"name": "x"}).status_code == 401


def test_limite_por_token(local, token, monkeypatch):
    monkeypatch.setattr(mcp_http.limiter, "limit", 3)
    assert [_rpc(local, token, "ping").status_code for _ in range(4)] == [200, 200, 200, 429]


# ---------- protocol ----------

def test_inicio_y_lista_de_herramientas(local, token):
    resp = _rpc(local, token, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": "t", "version": "1"}})
    result = resp.json()["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == "emuwarr"
    desconocida = _rpc(local, token, "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]
    assert desconocida["protocolVersion"] == protocol.PROTOCOL_VERSIONS[0]
    notificacion = local.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                              headers={**ACCEPT, "Authorization": f"Bearer {token}"})
    assert notificacion.status_code == 202
    lista = _rpc(local, token, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in lista} == {t.name for t in tools.TOOLS if t.scope == "read"}
    for herramienta in lista:
        assert herramienta["annotations"]["readOnlyHint"] is True
        assert herramienta["inputSchema"]["type"] == "object"


def test_errores_de_protocolo(local, token):
    cab = {**ACCEPT, "Authorization": f"Bearer {token}"}
    assert local.get("/mcp", headers=cab).status_code == 405
    assert local.delete("/mcp", headers=cab).status_code == 405
    assert local.post("/mcp", content=b"{no", headers=cab).json()["error"]["code"] == -32700
    assert local.post("/mcp", content=b"x", headers={**cab, "Content-Type": "text/plain"}).status_code == 415
    assert _rpc(local, token, "resources/list").json()["error"]["code"] == -32601
    assert _rpc(local, token, "tools/call", {"name": "upload_now"}).json()["error"]["code"] == -32602
    malos = _rpc(local, token, "tools/call", {"name": "search_library", "arguments": {"limit": 5000}}).json()
    assert malos["result"]["isError"] is True and "limit" in malos["result"]["content"][0]["text"]
    lote = local.post("/mcp", headers=cab, json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"},
                                                 {"jsonrpc": "2.0", "method": "notifications/initialized"}])
    assert lote.json() == [{"jsonrpc": "2.0", "id": 1, "result": {}}]


def test_un_permiso_sin_la_herramienta_no_la_ve():
    solo_nada = protocol.Client(name="x", scope="desconocido")
    assert protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, solo_nada)["result"]["tools"] == []


# ---------- tools ----------

@pytest.fixture
def datos(tmp_path, monkeypatch):
    """The demo library plus a key in every place one could leak from. The Panel's hourly TMDb check and the
    trackers' profile read would go out to the network: here they answer from what is stored."""
    monkeypatch.setattr("emuwarez_uploadrr.services.tmdb_health.tmdb_error", lambda conn: None)
    monkeypatch.setattr("emuwarez_uploadrr.services.emu_profile._fetch",
                        lambda conn, key, saved, tracker: {**saved, "error": f"sin red ({key})"})
    from emuwarez_uploadrr.services.demo_seed import seed_demo_data
    claves = {"emu": "EMUKEY-0123456789abcdef", "tmdb": "TMDBKEY-fedcba9876543210",
              "arr": "ARRKEY-aaaabbbbccccdddd"}
    with db() as conn:
        seed_demo_data(conn, str(tmp_path / "media"), str(tmp_path / "uploads"), "DEMO_SEED")
        set_setting(conn, "emu.api_key", claves["emu"])
        set_setting(conn, "tmdb.api_key", claves["tmdb"])
        conn.execute("UPDATE instances SET api_key = ?, url = ?",
                     (claves["arr"], f"http://radarr.lan:7878/?apikey={claves['arr']}"))
        item_id = conn.execute("SELECT id FROM library_items ORDER BY id LIMIT 1").fetchone()[0]
        job = conn.execute(
            "INSERT INTO upload_jobs (title, path, status, error_message, library_item_id, created_at, updated_at) "
            "VALUES ('Demo', '/media/movies/Demo.mkv', 'failed', ?, ?, datetime('now'), datetime('now'))",
            (f"GET https://emu-warez.com/api/torrents?api_token={claves['emu']} failed", item_id)).lastrowid
        conn.execute("INSERT INTO upload_job_logs (upload_job_id, level, message, created_at) "
                     "VALUES (?, 'ERROR', ?, datetime('now'))", (job, f"clave {claves['tmdb']} rechazada"))
    logging.getLogger("emuwarez.prueba").warning("la clave %s se coló en el registro", claves["arr"])
    return {"claves": claves, "item_id": item_id, "job_id": job}


def test_cada_herramienta_responde_sin_claves(local, token, token_process, datos):
    llamadas = {
        "library_summary": {}, "search_library": {"limit": 5}, "get_item": {"item_id": datos["item_id"]},
        "list_requests": {}, "list_uploads": {}, "get_upload": {"job_id": datos["job_id"]},
        "get_logs": {"query": "registro"}, "list_instances": {}, "tracker_status": {}, "get_sync_progress": {},
    }
    assert set(llamadas) == {t.name for t in tools.TOOLS if t.read_only}, "a new tool needs a call here"
    with db() as conn:
        secretos = mcp_tokens.stored_secrets(conn)
    assert set(datos["claves"].values()) <= set(secretos)
    for nombre, argumentos in llamadas.items():
        result = _call(local, token_process if tools.BY_NAME[nombre].scope == "process" else token, nombre, argumentos)
        texto = result["content"][0]["text"]
        assert result["isError"] is False, (nombre, texto)
        assert "generated_at" in result["structuredContent"]
        for clave in datos["claves"].values():
            assert clave not in texto, (nombre, clave)
        assert token not in texto
    fallo = _call(local, token, "get_upload", {"job_id": datos["job_id"]})["structuredContent"]
    assert fallo["job"]["status"] == "failed" and "api_token=***" in fallo["job"]["error_message"]
    assert "/media/" not in json.dumps(fallo)  # file names, never full paths
    registro = _call(local, token, "get_logs", {"query": "registro"})["structuredContent"]["items"]
    assert registro and "***" in registro[0]["message"]


def test_buscar_pagina(local, token, datos):
    primera = _call(local, token, "search_library", {"limit": 1})["structuredContent"]
    assert len(primera["items"]) == 1
    assert primera["total"] >= 1
    if primera["total"] > 1:
        assert primera["next_offset"] == 1
        segunda = _call(local, token, "search_library", {"limit": 1, "offset": 1})["structuredContent"]
        assert segunda["items"][0]["id"] != primera["items"][0]["id"]
    else:
        assert primera["next_offset"] is None
    vacia = _call(local, token, "search_library", {"query": "no-existe-nada-así"})["structuredContent"]
    assert vacia["items"] == [] and vacia["next_offset"] is None


def test_get_item_only_compares_with_trackers_that_have_a_key(local, token, datos):
    def compared():
        item = _call(local, token, "get_item", {"item_id": datos["item_id"]})["structuredContent"]
        return [tracker["tracker"] for tracker in item["trackers"]]
    assert "emu" in compared()
    with db() as conn:
        clear_setting(conn, "emu.api_key")
        conn.commit()
    assert "emu" not in compared()


def test_lo_que_no_existe_lo_dice(local, token):
    assert _call(local, token, "get_item", {"item_id": 999999})["structuredContent"]["error"] == "not_found"
    assert _call(local, token, "get_upload", {"job_id": 999999})["isError"] is True


def test_una_herramienta_que_falla_no_tumba_el_servidor(local, token, monkeypatch):
    def rota(args):
        raise RuntimeError("boom")
    monkeypatch.setitem(tools.BY_NAME, "list_instances",
                        tools.Tool("list_instances", "x", "x", tools.NoArgs, rota))
    result = _call(local, token, "list_instances")
    assert result["isError"] is True and "boom" not in result["content"][0]["text"]


def test_registro_desde_el_fichero_si_no_hay_memoria(isolated_db, monkeypatch):
    (isolated_db / "logs").mkdir()
    (isolated_db / "logs" / "app.log").write_text(
        "2026-12-18 10:00:00,001 INFO emuwarez.web: arrancado\n"
        "2026-12-18 10:00:01,002 ERROR emuwarez.subidas: falló la subida 7\n"
        "Traceback (most recent call last):\n", encoding="utf-8")
    monkeypatch.setattr("emuwarez_uploadrr.web.logging_setup._ring", collections.deque())
    data = tools.get_logs(tools.GetLogsArgs(level="WARNING"))
    assert [i["message"] for i in data["items"]] == ["falló la subida 7"]


# ---------- stdio ----------

def test_stdio_responde_linea_a_linea(isolated_db, datos):
    with connect(db_path()) as conn:
        init_db(conn)
        mcp_tokens.set_enabled(conn, True)
        conn.commit()
    entrada = io.StringIO("\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        "{roto",
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "list_instances", "arguments": {}}}),
    ]) + "\n")
    salida = io.StringIO()
    stdio.serve(entrada, salida)
    respuestas = [json.loads(linea) for linea in salida.getvalue().splitlines()]
    assert [r.get("id") for r in respuestas] == [1, None, 2]
    assert respuestas[1]["error"]["code"] == -32700
    assert respuestas[2]["result"]["isError"] is False
    assert datos["claves"]["arr"] not in salida.getvalue()


def test_stdio_apagado_sale_con_error(isolated_db, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert stdio.main() == 1
    salida = capsys.readouterr()
    assert salida.out == "" and "desactivado" in salida.err


def test_stdio_por_la_cli(isolated_db, monkeypatch, capsys):
    from emuwarez_uploadrr.cli import main
    with connect(db_path()) as conn:
        init_db(conn)
        mcp_tokens.set_enabled(conn, True)
        conn.commit()
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}) + "\n"))
    assert main(["mcp"]) == 0
    assert json.loads(capsys.readouterr().out) == {"jsonrpc": "2.0", "id": 9, "result": {}}


# ---------- migration ----------

def test_migracion_crea_la_tabla_desde_la_version_anterior(isolated_db):
    from emuwarez_uploadrr.database import SCHEMA_VERSION, _migrate_mcp_tokens, olvidar_esquema, set_state
    with db() as conn:
        conn.execute("DROP TABLE mcp_tokens")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    olvidar_esquema()
    with db() as conn:
        mcp_tokens.create_token(conn, "tras migrar", "read")
        _migrate_mcp_tokens(conn)  # twice is harmless
        assert [t["name"] for t in mcp_tokens.list_tokens(conn)] == ["tras migrar"]
        assert conn.execute("SELECT value FROM app_state WHERE key = 'schema_version'").fetchone()[0] == str(
            SCHEMA_VERSION)
    olvidar_esquema()


# ---------- what the review asked for ----------

def test_un_nombre_que_no_es_texto_es_un_error_y_stdio_sigue(isolated_db):
    raro = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": ["get_item"]}}
    assert protocol.handle_body(raro, stdio.STDIO_CLIENT)["error"]["code"] == protocol.INVALID_PARAMS


def test_un_fallo_inesperado_es_un_error_de_ese_mensaje(isolated_db, monkeypatch):
    def roto(message, client):
        raise RuntimeError("bug")
    monkeypatch.setattr(protocol, "handle", roto)
    entrada = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 4, "method": "ping"}) + "\n"
                          + json.dumps({"jsonrpc": "2.0", "id": 5, "method": "ping"}) + "\n")
    salida = io.StringIO()
    stdio.serve(entrada, salida, enabled=None)
    respuestas = [json.loads(linea) for linea in salida.getvalue().splitlines()]
    assert [(r["id"], r["error"]["code"]) for r in respuestas] == [(4, protocol.INTERNAL_ERROR),
                                                                    (5, protocol.INTERNAL_ERROR)]


def test_sin_poder_leer_las_claves_no_se_contesta(isolated_db, monkeypatch):
    def sin_base():
        raise protocol.SecretsUnavailable
    monkeypatch.setattr(protocol, "secret_values", sin_base)
    result = protocol.run_tool(tools.BY_NAME["get_logs"], {})
    assert result["isError"] is True and "structuredContent" not in result


def test_subidas_por_tracker_filtran_en_la_base_y_cuentan_el_total(local, token):
    with db() as conn:
        for n in range(5):
            conn.execute(
                "INSERT INTO upload_jobs (title, path, status, tracker, created_at, updated_at) "
                "VALUES (?, '/p', 'completed', ?, datetime('now', ?), datetime('now'))",
                (f"t{n}", "nobs" if n % 2 else "emu", f"-{n} minutes"))
    primera = _call(local, token, "list_uploads", {"tracker": "nobs", "limit": 1})["structuredContent"]
    assert primera["total"] == 2 and primera["next_offset"] == 1
    assert [i["tracker"] for i in primera["items"]] == ["nobs"]
    segunda = _call(local, token, "list_uploads", {"tracker": "nobs", "limit": 1, "offset": 1})["structuredContent"]
    assert segunda["next_offset"] is None and segunda["items"][0]["id"] != primera["items"][0]["id"]


def test_restaurar_una_copia_revoca_los_tokens(isolated_db, tmp_path):
    from emuwarez_uploadrr.services.backup_service import (
        RESTORE_CONFIRMATION, create_config_backup, restore_config_backup)
    with db() as conn:
        mcp_tokens.create_token(conn, "filtrado", "read")
    copia = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        mcp_tokens.revoke_all(conn)
    res = restore_config_backup(copia, dry_run=False, apply=True, confirmation=RESTORE_CONFIRMATION)
    assert res["ok"], res
    with db() as conn:
        assert mcp_tokens.list_tokens(conn) == []


# ---------- second review ----------

def test_una_clave_corta_tambien_se_tapa(isolated_db):
    with db() as conn:
        set_setting(conn, "emu.api_key", "k3y9")
        assert "k3y9" in mcp_tokens.stored_secrets(conn)
    assert "k3y9" not in protocol._scrub({"error_message": "rechazada la clave k3y9"}, protocol.secret_values())


def test_si_no_se_pueden_revocar_los_tokens_la_restauracion_falla(isolated_db, tmp_path, monkeypatch):
    import sqlite3

    from emuwarez_uploadrr.services import backup_service
    with db() as conn:
        mcp_tokens.create_token(conn, "filtrado", "read")
    copia = backup_service.create_config_backup(output_dir=tmp_path / "copias")["archive_path"]

    def rota(db_file, desde_id=0):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(backup_service, "_revocar_tokens_mcp", rota)
    res = backup_service.restore_config_backup(copia, dry_run=False, apply=True,
                                               confirmation=backup_service.RESTORE_CONFIRMATION)
    assert res["ok"] is False
    # The copy's file was emptied before it went live: the old token is gone anyway.
    with db() as conn:
        assert mcp_tokens.list_tokens(conn) == []


def test_si_no_se_pueden_borrar_los_tokens_de_la_copia_se_conserva_la_base(isolated_db, tmp_path, monkeypatch):
    import sqlite3

    from emuwarez_uploadrr.services import backup_service
    with db() as conn:
        mcp_tokens.create_token(conn, "de la copia", "read")
    copia = backup_service.create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        mcp_tokens.create_token(conn, "posterior", "read")

    class Rota(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith("DELETE FROM mcp_tokens"):
                raise sqlite3.OperationalError("disk I/O error")
            return super().execute(sql, *args)

    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "factory": Rota}))
    res = backup_service.restore_config_backup(copia, dry_run=False, apply=True,
                                               confirmation=backup_service.RESTORE_CONFIRMATION)
    monkeypatch.setattr(sqlite3, "connect", real)
    assert res["ok"] is False
    with db() as conn:  # the copy never went live: the database from before the restore is still there
        assert [t["name"] for t in mcp_tokens.list_tokens(conn)] == ["de la copia", "posterior"]


def test_tras_restaurar_los_ids_nuevos_no_repiten_los_de_antes(isolated_db, tmp_path):
    from emuwarez_uploadrr.services.backup_service import (
        RESTORE_CONFIRMATION, create_config_backup, restore_config_backup)
    with db() as conn:
        mcp_tokens.create_token(conn, "viejo", "read")
    copia = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        ultimo, _ = mcp_tokens.create_token(conn, "posterior", "read")
    assert restore_config_backup(copia, dry_run=False, apply=True, confirmation=RESTORE_CONFIRMATION)["ok"]
    with db() as conn:
        nuevo, _ = mcp_tokens.create_token(conn, "tras restaurar", "read")
    assert nuevo > ultimo


def test_el_estado_de_los_trackers_no_llama_al_tracker(local, token, monkeypatch):
    from emuwarez_uploadrr.services import emu_profile
    with db() as conn:
        set_setting(conn, "emu.api_key", "clave-de-emu-larga")
    llamadas = []
    monkeypatch.setattr(emu_profile, "_fetch", lambda *a, **k: llamadas.append(a) or {})
    data = _call(local, token, "tracker_status")["structuredContent"]
    assert llamadas == []
    assert data["trackers"][0]["configured"] is True and data["trackers"][0]["updated_at"] is None


def test_de_las_rutas_solo_sale_el_nombre_del_fichero():
    texto = "copiado de /data/media/Peli (2020)/a b.mkv a /config/x/d.mkv; ver https://emu-warez.com/t/5 el 2026/12/18"
    assert tools.without_dirs(texto) == "copiado de …/a b.mkv a …/d.mkv; ver https://emu-warez.com/t/5 el 2026/12/18"
    assert tools._file_name(r"D:\\Pelis\\Peli (2020)\\peli.mkv") == "peli.mkv"
    assert tools._file_name("/data/a/b.mkv") == "b.mkv"


def test_el_registro_no_lleva_rutas_y_since_vale_con_el_fichero(isolated_db, monkeypatch):
    (isolated_db / "logs").mkdir()
    fichero = isolated_db / "logs" / "app.log"
    fichero.write_text("2026-12-18 10:00:00,001 ERROR emuwarez.subidas: no se pudo leer /data/pelis/Peli/peli.mkv\n",
                       encoding="utf-8")
    monkeypatch.setattr("emuwarez_uploadrr.web.logging_setup._ring", collections.deque())
    primera = tools.get_logs(tools.GetLogsArgs())["items"]
    assert [i["message"] for i in primera] == ["no se pudo leer …/peli.mkv"]
    with fichero.open("a", encoding="utf-8") as fh:
        fh.write("2026-12-18 10:00:02,001 INFO emuwarez.web: otra\n")
    nuevas = tools.get_logs(tools.GetLogsArgs(since=primera[0]["seq"]))["items"]
    assert [i["message"] for i in nuevas] == ["otra"]


def test_un_lote_cuenta_cada_mensaje_y_tiene_tope(local, token, monkeypatch):
    monkeypatch.setattr(mcp_http.limiter, "limit", 5)
    cabeceras = {**ACCEPT, "Authorization": f"Bearer {token}"}
    ping = [{"jsonrpc": "2.0", "id": n, "method": "ping"} for n in range(4)]
    assert local.post("/mcp", json=ping, headers=cabeceras).status_code == 200
    assert local.post("/mcp", json=ping, headers=cabeceras).status_code == 429
    grande = [{"jsonrpc": "2.0", "id": n, "method": "ping"} for n in range(mcp_http.MAX_BATCH + 1)]
    mcp_http.limiter._hits.clear()
    resp = local.post("/mcp", json=grande, headers=cabeceras)
    assert resp.status_code == 400 and resp.json()["error"]["code"] == -32600


def test_muchos_tokens_malos_se_frenan_antes_de_la_base_y_quedan_en_el_registro(local, token, monkeypatch, caplog):
    monkeypatch.setattr(mcp_http.auth_failures, "limit", 3)
    malo = {**ACCEPT, "Authorization": "Bearer emwmcp_inventado"}
    with caplog.at_level(logging.WARNING, logger="emuwarez.mcp"):
        codigos = [local.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=malo).status_code
                   for _ in range(4)]
    assert codigos == [401, 401, 401, 429]
    assert "sin un token válido" in caplog.text and "emwmcp_inventado" not in caplog.text


def test_a_real_token_passes_from_an_address_held_off(local, token, auth_headers, monkeypatch):
    """Clients behind one address share its failures, not their consequences."""
    monkeypatch.setattr(mcp_http.auth_failures, "limit", 1)
    bad = {**ACCEPT, "Authorization": "Bearer emwmcp_inventado"}
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert [local.post("/mcp", json=ping, headers=bad).status_code for _ in range(2)] == [401, 429]
    assert _rpc(local, token, "ping").status_code == 200
    # One created during the block too, even if another request reads the tokens just before it is committed; once
    # revoked it is a bad token like any other.
    create = mcp_tokens.create_token

    def create_while_another_reads(conn, *args):
        created = create(conn, *args)
        with contextlib.closing(connect(db_path())) as other:
            mcp_tokens.remember_hashes(other)
        return created
    monkeypatch.setattr(mcp_tokens, "create_token", create_while_another_reads)
    made = local.post("/api/mcp/tokens", json={"name": "Otro", "scope": "read"}, headers=auth_headers).json()
    token_id, new = made["token"]["id"], made["secret"]
    assert _rpc(local, new, "ping").status_code == 200
    with db() as conn:
        mcp_tokens.revoke(conn, token_id)
    assert [_rpc(local, new, "ping").status_code for _ in range(2)] == [401, 429]
    assert _rpc(local, token, "ping").status_code == 200


def test_a_new_token_is_shown_even_if_the_hint_cannot_be_refreshed(local, auth_headers, monkeypatch):
    _activar(local, auth_headers)

    def locked(_conn):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(mcp_tokens, "remember_hashes", locked)
    made = local.post("/api/mcp/tokens", json={"name": "Otro", "scope": "read"}, headers=auth_headers)
    assert made.status_code == 200, made.text
    assert _rpc(local, made.json()["secret"], "ping").status_code == 200


def test_an_address_held_off_is_logged_once_a_minute(local, token, monkeypatch, caplog):
    monkeypatch.setattr(mcp_http.auth_failures, "limit", 1)
    bad = {**ACCEPT, "Authorization": "Bearer emwmcp_inventado"}
    with caplog.at_level(logging.WARNING, logger="emuwarez.mcp"):
        codes = [local.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=bad).status_code
                 for _ in range(5)]
    assert codes == [401, 429, 429, 429, 429]
    assert [r.getMessage() for r in caplog.records if "se le frena" in r.getMessage()] == [
        "MCP: testclient sigue con tokens malos; se le frena un minuto"]


def test_rutas_de_windows_y_de_red_tambien_pierden_las_carpetas():
    texto = r"fallo en C:\Users\ana\Media\film.mkv, C:/Users/ana/x.mkv y \\nas\pelis\a\b.mkv a las 10:00:01"
    assert tools.without_dirs(texto) == "fallo en …/film.mkv, …/x.mkv y …/b.mkv a las 10:00:01"


def test_ninguna_respuesta_lleva_carpetas(isolated_db):
    limpio = protocol._scrub({"reasons": ["Import failed: /data/private/film.mkv"], "n": 3}, [])
    assert limpio == {"reasons": ["Import failed: …/film.mkv"], "n": 3}


def test_buscar_en_el_registro_no_encuentra_carpetas_ocultas(monkeypatch):
    from emuwarez_uploadrr.web import logging_setup
    anillo = collections.deque([{"seq": 1, "time": "t", "level": "ERROR", "logger": "x",
                                 "message": "no se pudo leer /data/secreto/peli.mkv"}])
    monkeypatch.setattr(logging_setup, "_ring", anillo)
    assert tools.get_logs(tools.GetLogsArgs(query="secreto"))["items"] == []
    assert [i["message"] for i in tools.get_logs(tools.GetLogsArgs(query="peli"))["items"]] == ["no se pudo leer …/peli.mkv"]


def test_sin_poder_leer_los_ajustes_no_se_contesta(isolated_db, monkeypatch):
    from emuwarez_uploadrr.services import settings

    def rota(conn, *, strict=False):
        raise RuntimeError("no decodifica")
    monkeypatch.setattr(settings, "all_settings", rota)
    assert protocol.run_tool(tools.BY_NAME["get_logs"], {})["isError"] is True


def test_una_direccion_frenada_ve_404_si_se_apaga(local, auth_headers, token, monkeypatch):
    monkeypatch.setattr(mcp_http.auth_failures, "limit", 1)
    malo = {**ACCEPT, "Authorization": "Bearer emwmcp_inventado"}
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert local.post("/mcp", json=ping, headers=malo).status_code == 401
    assert local.post("/mcp", json=ping, headers=malo).status_code == 429
    local.put("/api/mcp", json={"enabled": False}, headers=auth_headers)
    import emuwarez_uploadrr.database as database
    monkeypatch.setattr(database, "db", lambda *a, **k: pytest.fail("a throttled address must not open the DB"))
    assert local.post("/mcp", json=ping, headers=malo).status_code == 404


def test_una_lectura_anterior_no_devuelve_el_encendido_tras_apagarlo(isolated_db, monkeypatch):
    """A read that saw the old value before the switch-off commit can't put it back in the hint."""
    with db() as conn:
        mcp_tokens.set_enabled(conn, True)
    real = mcp_tokens.get_setting_canonical

    def lectura_lenta(conn, key):
        valor = real(conn, key)  # still "true": read before the switch-off
        with db() as otra:
            mcp_tokens.set_enabled(otra, False)
        return valor

    with db() as conn:
        monkeypatch.setattr(mcp_tokens, "get_setting_canonical", lectura_lenta)
        assert mcp_tokens.is_enabled(conn) is True
        monkeypatch.setattr(mcp_tokens, "get_setting_canonical", real)
    assert mcp_tokens.last_known_enabled() is False
    with db() as conn:
        assert mcp_tokens.is_enabled(conn) is False


def test_un_token_pedido_con_una_sesion_ya_revocada_no_se_guarda(isolated_db):
    from emuwarez_uploadrr.web.services import auth_service
    with db() as conn:
        assert auth_service.create_mcp_token_for_session(conn, "sesion-que-no-existe", "x", "read") is None
        assert mcp_tokens.list_tokens(conn) == []


def test_stdio_se_cierra_al_apagarlo(isolated_db):
    entrada = io.StringIO("\n".join(json.dumps({"jsonrpc": "2.0", "id": n, "method": "ping"}) for n in (1, 2)) + "\n")
    salida = io.StringIO()
    respuestas = iter([True, False])
    stdio.serve(entrada, salida, enabled=lambda: next(respuestas))
    assert [json.loads(linea)["id"] for linea in salida.getvalue().splitlines()] == [1]


def test_stdio_con_una_base_mas_nueva_lo_dice_por_stderr(isolated_db, monkeypatch, capsys):
    from emuwarez_uploadrr.cli import main
    from emuwarez_uploadrr.database import SCHEMA_VERSION, olvidar_esquema, set_state
    with db() as conn:
        mcp_tokens.set_enabled(conn, True)
        set_state(conn, "schema_version", str(SCHEMA_VERSION + 1))  # left by a newer eMuwarr
    olvidar_esquema()
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"))
    try:
        assert main(["mcp"]) == 1
    finally:
        olvidar_esquema()
    salida = capsys.readouterr()
    assert salida.out == "" and "✗" in salida.err and "desactivado" not in salida.err


def test_la_cli_no_acepta_otra_base(isolated_db, tmp_path, capsys):
    from emuwarez_uploadrr.cli import main
    assert main(["--db", str(tmp_path / "otra.db"), "mcp"]) == 2
    assert "CONFIG_DIR" in capsys.readouterr().err


# ---------- process scope ----------

@pytest.fixture
def token_process(local, auth_headers):
    _activar(local, auth_headers)
    resp = local.post("/api/mcp/tokens", json={"name": "Open WebUI", "scope": "process"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["secret"]


PROCESOS = {"sync_library", "sync_requests", "sync_catalog", "read_my_uploads"}


def test_solo_un_token_process_ve_y_lanza_las_sincronizaciones(local, token, token_process):
    lectura = {t["name"] for t in _rpc(local, token, "tools/list").json()["result"]["tools"]}
    assert not lectura & (PROCESOS | {"get_sync_progress"})
    assert _rpc(local, token, "tools/call", {"name": "sync_library"}).json()["error"]["code"] == -32602
    proceso = {t["name"]: t for t in _rpc(local, token_process, "tools/list").json()["result"]["tools"]}
    assert PROCESOS | {"get_sync_progress"} <= set(proceso) and lectura <= set(proceso)
    for nombre in PROCESOS:
        anot = proceso[nombre]["annotations"]
        assert anot["readOnlyHint"] is False and anot["destructiveHint"] is False and anot["idempotentHint"] is True
    # Nothing that uploads, deletes or changes settings, in any scope.
    for nombre in proceso:
        assert not any(p in nombre for p in ("upload_", "delete", "remove", "setting", "retry", "cancel"))


def test_las_sincronizaciones_usan_los_mismos_arranques_y_frenos(local, token_process, monkeypatch, caplog):
    llamadas = []
    monkeypatch.setattr("emuwarez_uploadrr.services.library.start_library_sync_background",
                        lambda include_episodes=True: llamadas.append("lib") or {"status": "started"})
    monkeypatch.setattr("emuwarez_uploadrr.services.requests.start_requests_sync_background",
                        lambda force=False: llamadas.append(("req", force)) or {"status": "throttled",
                                                                                 "wait_seconds": 120})
    monkeypatch.setattr("emuwarez_uploadrr.services.emu_catalog.start_emu_sync_background",
                        lambda force=False, mode="incremental": llamadas.append(("cat", force, mode))
                        or {"status": "busy", "message": "hay una subida en marcha"})
    with caplog.at_level(logging.INFO, logger="emuwarez.mcp"):
        assert _call(local, token_process, "sync_library")["structuredContent"]["status"] == "started"
        assert _call(local, token_process, "sync_requests")["structuredContent"]["wait_seconds"] == 120
        assert _call(local, token_process, "sync_catalog", {"mode": "full"})["structuredContent"]["status"] == "busy"
    assert llamadas == ["lib", ("req", False), ("cat", False, "full")]
    assert "Open WebUI llama a sync_library" in caplog.text
    assert _call(local, token_process, "sync_catalog", {"mode": "todo"})["isError"] is True


def test_leer_tus_subidas_lanza_la_tarea_en_un_hilo(local, token_process, monkeypatch):
    from emuwarez_uploadrr.services import scheduler
    hecho = []
    monkeypatch.setattr(scheduler, "run_scheduled_task",
                        lambda conn, key, manual=False: hecho.append((key, manual)) or {})
    monkeypatch.setattr(tools, "_in_background", lambda fn, name: fn())
    resp = _call(local, token_process, "read_my_uploads")["structuredContent"]
    assert resp["status"] == "started"
    assert hecho == [(scheduler.TASK_EMU_MIS_SUBIDAS, True)]
    assert tools._my_uploads_running is False  # released when the run ends
    tools._last_start.clear()
    monkeypatch.setattr(scheduler, "running_task_keys", lambda: frozenset({scheduler.TASK_EMU_MIS_SUBIDAS}))
    assert _call(local, token_process, "read_my_uploads")["structuredContent"]["already_running"] is True
    assert len(hecho) == 1


def test_dos_lecturas_de_tus_subidas_a_la_vez_lanzan_una(local, token_process, monkeypatch):
    """The second call sees the first one's reservation even before its thread has started the task."""
    hilos = []
    monkeypatch.setattr(tools, "_in_background", lambda fn, name: hilos.append(fn))
    primera = _call(local, token_process, "read_my_uploads")["structuredContent"]
    segunda = _call(local, token_process, "read_my_uploads")["structuredContent"]
    assert primera["status"] == "started" and "already_running" not in primera
    assert segunda["already_running"] is True
    assert len(hilos) == 1
    progreso = _call(local, token_process, "get_sync_progress")["structuredContent"]["my_uploads"]
    assert progreso["active"] is True and "last_status" in progreso


def test_biblioteca_y_tus_subidas_tienen_un_respiro_entre_llamadas(local, token_process, monkeypatch):
    from emuwarez_uploadrr.services import scheduler
    lanzadas = []
    monkeypatch.setattr("emuwarez_uploadrr.services.library.start_library_sync_background",
                        lambda include_episodes=True: lanzadas.append("lib") or {"status": "started"})
    monkeypatch.setattr(scheduler, "run_scheduled_task", lambda conn, key, manual=False: lanzadas.append(key) or {})
    monkeypatch.setattr(tools, "_in_background", lambda fn, name: fn())
    assert _call(local, token_process, "sync_library")["structuredContent"]["status"] == "started"
    otra = _call(local, token_process, "sync_library")["structuredContent"]
    assert otra["status"] == "throttled" and 0 < otra["wait_seconds"] <= tools.MCP_COOLDOWN["sync_library"]
    assert _call(local, token_process, "read_my_uploads")["structuredContent"]["status"] == "started"
    assert _call(local, token_process, "read_my_uploads")["structuredContent"]["status"] == "throttled"
    assert lanzadas == ["lib", scheduler.TASK_EMU_MIS_SUBIDAS]
    # Once the pause is over, it starts again.
    tools._last_start["sync_library"] -= tools.MCP_COOLDOWN["sync_library"] + 1
    assert _call(local, token_process, "sync_library")["structuredContent"]["status"] == "started"
    assert lanzadas.count("lib") == 2


def test_tus_subidas_saltada_devuelve_el_turno_y_lo_dice(local, token_process, monkeypatch):
    from emuwarez_uploadrr.services import scheduler
    monkeypatch.setattr(scheduler, "run_scheduled_task", lambda conn, key, manual=False: {
        "task_key": key, "status": "skipped", "summary": "hay una subida en marcha"})
    monkeypatch.setattr(tools, "_in_background", lambda fn, name: fn())
    assert _call(local, token_process, "read_my_uploads")["structuredContent"]["status"] == "started"
    ultimo = _call(local, token_process, "get_sync_progress")["structuredContent"]["my_uploads"]["last_mcp_start"]
    assert ultimo == {"status": "skipped", "summary": "hay una subida en marcha"}
    # Nothing was read, so the pause doesn't apply.
    assert _call(local, token_process, "read_my_uploads")["structuredContent"]["status"] == "started"


def test_un_arranque_que_falla_devuelve_el_turno(local, token_process, monkeypatch):
    def rota(include_episodes=True):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr("emuwarez_uploadrr.services.library.start_library_sync_background", rota)
    assert _call(local, token_process, "sync_library")["isError"] is True
    assert "sync_library" not in tools._last_start

    def sin_hilo(fn, name):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(tools, "_in_background", sin_hilo)
    assert _call(local, token_process, "read_my_uploads")["isError"] is True
    assert "read_my_uploads" not in tools._last_start and tools._my_uploads_running is False


def test_dos_arranques_del_catalogo_a_la_vez_solo_admiten_uno(isolated_db, monkeypatch):
    import threading as th

    from emuwarez_uploadrr.services import emu_catalog
    with db():
        pass  # creates the schema
    monkeypatch.setattr(emu_catalog, "motivo_subida_en_marcha", lambda conn: None)
    hilos = []
    monkeypatch.setattr(emu_catalog, "publish", lambda *a, **k: None)
    barrera = th.Barrier(2)
    real = emu_catalog.seconds_until_next_sync

    def lento(conn, mode="incremental"):
        try:
            barrera.wait(timeout=0.5)  # both starts reach the throttle check together, if they can
        except th.BrokenBarrierError:
            pass
        return real(conn, mode)
    monkeypatch.setattr(emu_catalog, "seconds_until_next_sync", lento)
    respuestas = []
    hs = [th.Thread(target=lambda: respuestas.append(emu_catalog.start_emu_sync_background(mode="full")))
          for _ in range(2)]
    # Built above with the real Thread; from here the catalog's own worker thread is only recorded, never run.
    monkeypatch.setattr(emu_catalog.threading, "Thread", lambda target, daemon: hilos.append(target) or
                        type("H", (), {"start": lambda self: None})())
    try:
        for h in hs:
            h.start()
        for h in hs:
            h.join()
        assert len(hilos) == 1
        assert sorted(r["status"] for r in respuestas) == ["started", "throttled"]
    finally:
        emu_catalog._set_progress(active=False)


def test_un_hilo_del_catalogo_que_no_arranca_devuelve_el_freno(isolated_db, monkeypatch):
    from emuwarez_uploadrr.database import get_state, set_state
    from emuwarez_uploadrr.services import emu_catalog
    with db() as conn:
        set_state(conn, emu_catalog.SYNC_STATE_KEY, "2020-01-01T00:00:00+00:00")
    monkeypatch.setattr(emu_catalog, "motivo_subida_en_marcha", lambda conn: None)
    eventos = []
    monkeypatch.setattr(emu_catalog, "publish", lambda evento, datos: eventos.append(evento))

    def sin_hilos(target, daemon):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(emu_catalog.threading, "Thread", sin_hilos)
    with pytest.raises(RuntimeError):
        emu_catalog.start_emu_sync_background(mode="full")
    with db() as conn:
        assert get_state(conn, emu_catalog.SYNC_STATE_KEY) == "2020-01-01T00:00:00+00:00"
        assert not get_state(conn, emu_catalog.FULL_SYNC_STATE_KEY)
        assert emu_catalog.seconds_until_next_sync(conn, "full") == 0
    assert emu_catalog.get_sync_progress()["active"] is False
    assert eventos == [emu_catalog.EVENT_SYNC_STARTED, emu_catalog.EVENT_SYNC_FINISHED]


def test_stdio_solo_lee():
    """stdio is another process: it can't share the server's sync guards or see its progress, so it gets neither."""
    nombres = {t["name"] for t in protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                                  stdio.STDIO_CLIENT)["result"]["tools"]}
    assert nombres == {n for n, tool in tools.BY_NAME.items() if tool.scope != "process"}
    assert not nombres & (PROCESOS | {"get_sync_progress"})
    llamada = protocol.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "get_sync_progress", "arguments": {}}}, stdio.STDIO_CLIENT)
    assert llamada["error"]["code"] == -32602


