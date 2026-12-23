"""El registro de una subida como fichero y el diagnóstico para un informe: sin claves, y sin rutas, release ni grupo
cuando se pide ocultarlos."""
from __future__ import annotations

import json
import logging

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services.failure_report import diagnostics, upload_log, uploadrr_contract
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.services.upload_execution import append_upload_log

RUTA = "/data/media/peliculas/La Peli (2020)/La.Peli.2020.1080p.WEB-DL.DDP5.1.H.264-GRUPO.mkv"
CLAVE = "clave8secreta4conocida2"            # la misma en todos los ajustes con clave
CLAVE_DEL_YAML = "solo9en3el7config0yaml"   # escrita a mano en el config.yaml de Uploadrr
CLAVE_DE_URL = "nunca5guardada1en8ajustes"   # solo aparece en una URL con api_token=
CLAVE_DE_CABECERA = "cabecera6bearer2secreta"


@pytest.fixture
def conn(isolated_db, tmp_path):
    c = connect(db_path())
    init_db(c)
    uploadrr = tmp_path / "Uploadrr"
    (uploadrr / "data").mkdir(parents=True)
    (uploadrr / "data" / "config.yaml").write_text(
        "TRACKERS:\n  EMU:\n    api_key: \"EMU_API_KEY\"\n  FL:\n    password: \"" + CLAVE_DEL_YAML + "\"\n"
        "SCREENS:\n  API_KEYS:\n    imgbb: " + CLAVE_DEL_YAML[::-1] + "\n  keep_quiet: true\n",
        encoding="utf-8")
    set_setting(c, "uploadrr.path", str(uploadrr))
    for ajuste in ("emu.api_key", "nobs.api_key", "mnv.api_key", "tmdb.api_key", "qbit.password", "imghost.key.imgbb"):
        set_setting(c, ajuste, CLAVE)
    set_setting(c, "upload_tags", json.dumps(["GRUPO"]))
    c.commit()
    yield c
    c.close()


def _subida(conn, *, status="failed", tracker="nobs") -> int:
    jid = conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, source_path, prepared_path, tracker, exit_code,"
        " error_message, created_at, updated_at) VALUES ('La Peli', ?, ?, 'finalizing', ?, ?, ?, 1, ?,"
        " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (RUTA, status, RUTA, "/config/Uploadrr/uploads/La.Peli.2020.1080p.WEB-DL.DDP5.1.H.264-GRUPO.mkv", tracker,
         f"Uploadrr terminó con código 1 (clave {CLAVE})"),
    ).lastrowid
    conn.commit()
    for linea in (
        f"Analizando {RUTA}",
        f"Clave en claro: {CLAVE} y la del yaml {CLAVE_DEL_YAML} y la del host {CLAVE_DEL_YAML[::-1]}",
        f"GET https://nobs.rawsmoke.net/api/torrents/filter?api_token={CLAVE_DE_URL}&name=x",
        f"Authorization: Bearer {CLAVE_DE_CABECERA}",
        "Duplicado: La.Peli.2020.1080p.BluRay-GRUPO ya está",
        "Torrent URL: https://nobs.rawsmoke.net/torrents/7",
    ):
        append_upload_log(jid, "info", linea, stream="stdout", conn=conn)
    return jid


def _sin_claves(texto: str) -> None:
    for clave in (CLAVE, CLAVE_DEL_YAML, CLAVE_DEL_YAML[::-1], CLAVE_DE_URL, CLAVE_DE_CABECERA):
        assert clave not in texto, clave


def test_no_key_appears_in_file_or_diagnostic(conn):
    jid = _subida(conn)
    for texto in (
        upload_log(conn, jid),
        upload_log(conn, jid, hide=True),
        diagnostics(conn, job_id=jid),
        diagnostics(conn, job_id=jid, hide=False),
        diagnostics(conn),
    ):
        _sin_claves(texto)
    # Lo que no es una clave sigue ahí: el ejemplo del config.yaml no se toma por una.
    assert "Torrent URL: https://nobs.rawsmoke.net/torrents/7" in upload_log(conn, jid)


def test_file_has_the_header_and_all_lines(conn):
    jid = _subida(conn)
    texto = upload_log(conn, jid)
    cabecera = texto.splitlines()[:4]
    assert cabecera[0].startswith("# eMuwarr ")
    assert cabecera[1] == f"# Subida {jid} · N.O.B.S · estado failed · código de salida 1"
    assert cabecera[2].startswith("# Error: Uploadrr terminó con código 1")
    assert cabecera[3] == "# 6 líneas"
    assert "recortado" not in texto
    assert RUTA in texto  # sin ocultar, el fichero es para uno mismo


def test_hiding_redacts_paths_release_and_group_but_not_urls(conn):
    jid = _subida(conn)
    for texto in (upload_log(conn, jid, hide=True), diagnostics(conn, job_id=jid)):
        assert "GRUPO" not in texto
        assert "WEB-DL.DDP5.1" not in texto  # el nombre del fichero que se sube
        assert "La.Peli.2020.1080p.BluRay-<grupo> ya está" in texto  # otro release, con el grupo tapado
        assert "/data" not in texto and "/config" not in texto and "(2020)" not in texto
        assert "Analizando <ruta>" in texto
        # The torrent's number says who uploaded what; the rest of its URL and other URLs stay.
        assert "Torrent URL: https://nobs.rawsmoke.net/torrents/<id>" in texto
        assert "torrents/7" not in texto
        assert "https://nobs.rawsmoke.net/api/torrents/filter?api_token=" in texto
        assert "# Rutas, nombre del release y grupos ocultos" in texto


def test_hiding_drops_the_number_of_a_torrent_download_link(conn):
    jid = _subida(conn)
    append_upload_log(jid, "info", "Descargando https://nobs.rawsmoke.net/torrent/download/12345.abc, listo",
                      stream="stdout", conn=conn)
    texto = upload_log(conn, jid, hide=True)
    assert "https://nobs.rawsmoke.net/torrent/download/<id>, listo" in texto
    assert "12345" not in texto
    assert "https://nobs.rawsmoke.net/torrent/download/12345.abc" in upload_log(conn, jid)


def test_says_if_the_log_is_missing_lines(conn):
    jid = _subida(conn, status="completed")
    append_upload_log(jid, "info", "x" * 9000, conn=conn)
    conn.execute("DELETE FROM upload_job_logs WHERE upload_job_id = ? AND sequence <= 2", (jid,))
    conn.commit()
    texto = upload_log(conn, jid)
    assert "# Registro recortado: faltan las 2 primeras líneas" in texto
    assert "# 1 línea(s) cortadas a 8000 caracteres" in texto


def test_diagnostic_has_version_contract_checks_trackers_and_the_end(conn):
    jid = _subida(conn)
    for i in range(60):
        append_upload_log(jid, "info", f"línea {i}", conn=conn)
    texto = diagnostics(conn, job_id=jid)
    assert texto.startswith("eMuwarr ")
    assert "Uploadrr: sin contrato de eventos" in texto  # el checkout de la prueba no lo trae
    assert "Trackers: eMuwarez (con clave), N.O.B.S (con clave), Milnueve (con clave)" in texto
    assert "Comprobaciones:" in texto and "config_dir:" in texto
    assert "# Últimas 40 líneas" in texto
    assert "línea 59" in texto and "línea 19" not in texto


def test_upload_that_does_not_exist(conn):
    assert upload_log(conn, 999) is None
    assert diagnostics(conn, job_id=999) is None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def test_log_download(client, auth_headers, conn):
    jid = _subida(conn)
    r = client.get(f"/api/uploads/{jid}/logs/descarga", headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert r.headers["content-disposition"] == f'attachment; filename="subida-{jid}.log"'
    _sin_claves(r.text)
    assert RUTA in r.text
    oculto = client.get(f"/api/uploads/{jid}/logs/descarga?ocultar=true", headers=auth_headers).text
    assert "GRUPO" not in oculto
    assert client.get("/api/uploads/999/logs/descarga", headers=auth_headers).status_code == 404
    assert client.get(f"/api/uploads/{jid}/logs/descarga").status_code == 401


def test_report_to_copy(client, auth_headers, conn):
    jid = _subida(conn)
    r = client.get(f"/api/runtime/diagnostics/informe?job_id={jid}", headers=auth_headers)
    assert r.status_code == 200
    assert "GRUPO" not in r.text  # oculta por defecto: es para pegar en un issue
    _sin_claves(r.text)
    assert client.get("/api/runtime/diagnostics/informe", headers=auth_headers).status_code == 200
    assert client.get("/api/runtime/diagnostics/informe?job_id=999", headers=auth_headers).status_code == 404
    assert client.get("/api/runtime/diagnostics/informe").status_code == 401


# ---------------------------------------------------------------------------
# DEBUG temporal
# ---------------------------------------------------------------------------

@pytest.fixture
def nivel_de_siempre():
    from emuwarez_uploadrr.web import logging_setup
    raiz = logging.getLogger()
    antes = raiz.level
    yield logging_setup
    logging_setup.set_debug(False)
    raiz.setLevel(antes)


def test_debug_for_an_hour_then_back_to_info(client, auth_headers, nivel_de_siempre):
    assert client.get("/api/logs/nivel", headers=auth_headers).json() == {"debug_hasta": None}
    r = client.put("/api/logs/nivel", json={"debug": True}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["debug_hasta"]
    assert logging.getLogger().level == logging.DEBUG
    temporizador = nivel_de_siempre._debug["temporizador"]
    assert temporizador.interval == nivel_de_siempre.DEBUG_SECONDS == 3600
    # Pasada la hora:
    temporizador.cancel()
    nivel_de_siempre._back_to_info()
    assert logging.getLogger().level == logging.INFO
    assert client.get("/api/logs/nivel", headers=auth_headers).json() == {"debug_hasta": None}


def test_turning_debug_off_manually_and_on_again_restarts_the_hour(client, auth_headers, nivel_de_siempre):
    client.put("/api/logs/nivel", json={"debug": True}, headers=auth_headers)
    primero = nivel_de_siempre._debug["temporizador"]
    client.put("/api/logs/nivel", json={"debug": True}, headers=auth_headers)
    assert not primero.is_alive() or primero.finished.is_set()
    assert client.put("/api/logs/nivel", json={"debug": False}, headers=auth_headers).json() == {"debug_hasta": None}
    assert logging.getLogger().level == logging.INFO
    assert nivel_de_siempre._debug["temporizador"] is None
    assert client.put("/api/logs/nivel", json={"debug": True}).status_code == 401


def test_key_quoted_in_a_url_does_not_appear_either(conn):
    set_setting(conn, "qbit.password", "p@ss/w0rd!x+y")
    conn.commit()
    jid = _subida(conn)
    append_upload_log(jid, "error", "qui rechaza /proxy/p%40ss%2Fw0rd%21x%2By/api/v2", conn=conn)
    texto = upload_log(conn, jid)
    assert "w0rd" not in texto


def test_quoted_config_key_is_taken_whole(conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution.comun import _collect_secrets
    config = tmp_path / "Uploadrr" / "data" / "config.yaml"
    config.write_text('TRACKERS:\n  FL:\n    password: "con espacio 12345 #y"\n    token_refresh: true\n', encoding="utf-8")
    assert "con espacio 12345 #y" in _collect_secrets(conn)
    assert "true" not in _collect_secrets(conn)


def test_releases_own_group_is_redacted_even_if_not_in_config(conn):
    set_setting(conn, "upload_tags", "[]")
    conn.commit()
    jid = _subida(conn)
    append_upload_log(jid, "info", "Capítulo: Show.S01E02.1080p-GRUPO.mkv", conn=conn)
    append_upload_log(jid, "info", "POST /api/uploads/12/retry 500", conn=conn)
    texto = upload_log(conn, jid, hide=True)
    assert "GRUPO" not in texto
    assert "POST /api/uploads/12/retry 500" in texto  # las rutas de la API no dicen nada de quien sube


def test_old_timer_does_not_turn_off_renewed_debug(nivel_de_siempre):
    nivel_de_siempre.set_debug(True)
    viejo = nivel_de_siempre._debug["temporizador"]
    nivel_de_siempre.set_debug(True)
    nivel_de_siempre._back_to_info(viejo)  # el viejo vence justo después de renovar
    assert logging.getLogger().level == logging.DEBUG
    assert nivel_de_siempre.debug_until() is not None


def test_in_a_pack_episodes_and_their_groups_are_redacted(conn, tmp_path):
    pack = tmp_path / "Serie S01 (2024)" / "Serie.S01.1080p.WEB-DL-GRUPO"
    pack.mkdir(parents=True)
    (pack / "Serie.S01E01.1080p.WEB-DL-OTRO.mkv").write_bytes(b"")
    jid = conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, source_path, tracker) VALUES ('Serie', ?, 'failed', 'x', ?, 'emu')",
        (str(pack), str(pack))).lastrowid
    conn.commit()
    append_upload_log(jid, "info", "Preparando Serie.S01E01.1080p.WEB-DL-OTRO", conn=conn)
    append_upload_log(jid, "info", "Hash de Serie.S01E02.1080p.WEB-DL-TERCERO.mkv", conn=conn)
    texto = upload_log(conn, jid, hide=True)
    for fuera in ("OTRO", "TERCERO", "GRUPO", "Serie S01 (2024)", "S01E01", "S01E02"):
        assert fuera not in texto, fuera


def test_diagnostic_redacts_whole_config_path_with_spaces(conn, tmp_path, monkeypatch):
    carpeta = tmp_path / "Juan Perez" / "emuwarr"
    carpeta.mkdir(parents=True)
    monkeypatch.setenv("CONFIG_DIR", str(carpeta))
    texto = diagnostics(conn)
    assert "Perez" not in texto and "Juan" not in texto


def test_config_keys_as_yaml_reads_them_and_without_the_examples(conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution.comun import _collect_secrets
    config = tmp_path / "Uploadrr" / "data" / "config.yaml"
    config.write_text(
        "TRACKERS:\n"
        "  A:\n    password: 'abc''def1234'\n"            # comilla escapada: la clave es abc'def1234
        "  B:\n    password: correcthorsebattery\n"       # sin números también
        "  C:\n    passkey: 12345678\n"                   # un entero para YAML
        "  EMU:\n    api_key: \"EMU_API_KEY\"\n"           # los ejemplos del config, no
        "  FL:\n    password: \"password\"\n    PASS_KEY: \"FL_Password\"\n"
        "  BHDTV:\n    api_key: \"found under https://www.bit-hdtv.com/my.php\"\n"
        "SCREENS:\n  API_KEYS: {imgbb: 'hostSecret123', ptpimg: null}\n",
        encoding="utf-8")
    secretos = _collect_secrets(conn)
    for clave in ("abc'def1234", "correcthorsebattery", "12345678", "hostSecret123"):
        assert clave in secretos, clave
    for ejemplo in ("EMU_API_KEY", "password", "FL_Password", "found under https://www.bit-hdtv.com/my.php"):
        assert ejemplo not in secretos, ejemplo
    jid = _subida(conn)
    append_upload_log(jid, "error", "Credencial rechazada: correcthorsebattery / hostSecret123 / abc'def1234", conn=conn)
    for texto in (upload_log(conn, jid), diagnostics(conn, job_id=jid)):
        assert "correcthorsebattery" not in texto and "hostSecret123" not in texto and "abc'def1234" not in texto


def test_quoted_path_is_redacted_whole(conn):
    jid = _subida(conn)
    append_upload_log(jid, "error", "Error en '/mnt/Juan Perez/cache/fichero.txt' al leer", conn=conn)
    texto = upload_log(conn, jid, hide=True)
    assert "Error en '<ruta>' al leer" in texto
    assert "Perez" not in texto


def test_quoted_path_with_the_other_quote_inside(conn):
    jid = _subida(conn)
    append_upload_log(jid, "error", 'Error en "/mnt/Juan O\'Connor/cache/fichero.txt" al leer', conn=conn)
    texto = upload_log(conn, jid, hide=True)
    assert 'Error en "<ruta>" al leer' in texto
    assert "Connor" not in texto


def test_unquoted_key_with_spaces_and_a_comment(conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution.comun import _collect_secrets
    config = tmp_path / "Uploadrr" / "data" / "config.yaml"
    config.write_text("TRACKERS:\n  X:\n    password: red fox battery  # la de X\n    api_key: k3y12345678 # otra\n",
                      encoding="utf-8")
    secretos = _collect_secrets(conn)
    assert "red fox battery" in secretos and "k3y12345678" in secretos
    jid = _subida(conn)
    append_upload_log(jid, "error", "Rechazada: red fox battery", conn=conn)
    for texto in (upload_log(conn, jid), diagnostics(conn, job_id=jid)):
        assert "red fox battery" not in texto


def test_integer_in_an_inline_map_is_read_as_text_and_breaks_nothing(conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution.comun import _collect_secrets, redact_secrets
    config = tmp_path / "Uploadrr" / "data" / "config.yaml"
    config.write_text("SCREENS:\n  API_KEYS: {imgbb: 12345678, ptpimg: null}\n", encoding="utf-8")
    secretos = _collect_secrets(conn)
    assert "12345678" in secretos
    assert all(isinstance(s, str) for s in secretos)  # el registro en vivo hace len() de cada una
    assert redact_secrets("clave 12345678", secretos) == "clave ***REDACTED***"
    jid = _subida(conn)
    append_upload_log(jid, "error", "imgbb rechaza la clave 12345678", conn=conn)
    for texto in (upload_log(conn, jid), upload_log(conn, jid, hide=True),
                  diagnostics(conn, job_id=jid), diagnostics(conn, job_id=jid, hide=False)):
        assert "12345678" not in texto


def test_group_the_library_has_now_is_redacted_too(conn):
    """A copy whose original was replaced names the library's new group in its error (copy_source_changed_reason)."""
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "release_group, updated_at) VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', 'OTROGRUPO', "
                 "CURRENT_TIMESTAMP)")
    iid = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
    jid = _subida(conn)
    source = conn.execute("INSERT INTO upload_jobs (title, path, status, stage, nomenclature_snapshot_json, created_at, "
                          "updated_at) VALUES ('X', '', 'completed', 'completed', '{\"release_tag\": \"VIEJOGRUPO\"}', "
                          "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)").lastrowid
    conn.execute("UPDATE upload_jobs SET library_item_id = ?, copia_de_job_id = ?, error_message = ? WHERE id = ?",
                 (iid, source, "ahora es de OTROGRUPO y se subió el de VIEJOGRUPO", jid))
    conn.commit()
    texto = upload_log(conn, jid, hide=True)
    assert "OTROGRUPO" not in texto and "VIEJOGRUPO" not in texto and "ahora es de <grupo>" in texto


def test_a_group_that_contains_another_is_hidden_whole(conn):
    set_setting(conn, "upload_tags", '["TEAM"]')
    conn.commit()
    jid = _subida(conn)
    append_upload_log(jid, "info", "ahora es de TEAM-X", conn=conn)
    conn.execute("UPDATE upload_jobs SET nomenclature_snapshot_json = '{\"release_tag\": \"TEAM-X\"}' WHERE id = ?",
                 (jid,))
    conn.commit()
    texto = upload_log(conn, jid, hide=True)
    assert "-X" not in texto.split("ahora es de")[-1]


def test_the_diagnostic_says_what_an_upload_needs_that_the_uploadrr_lacks(tmp_path):
    """Three things an upload is not launched without; the last two are flags of the contract a checkout can lack."""
    from tests.test_uploadrr_events import CONTRATO

    contract = json.loads(CONTRATO.read_text(encoding="utf-8"))
    (tmp_path / "contrato_eventos.json").write_text(json.dumps(contract), encoding="utf-8")
    assert uploadrr_contract(str(tmp_path)) == "contrato de eventos, config por subida, ficheros de tracker por subida"
    contract["tracker_files"] -= 1  # a reader that predates the validation rules
    (tmp_path / "contrato_eventos.json").write_text(json.dumps(contract), encoding="utf-8")
    assert uploadrr_contract(str(tmp_path)) == ("contrato de eventos, config por subida; no como esta versión: "
                                               "ficheros de tracker por subida (no se lanza ninguna subida)")
    contract["tracker_files"] += 2  # or one step ahead
    (tmp_path / "contrato_eventos.json").write_text(json.dumps(contract), encoding="utf-8")
    assert uploadrr_contract(str(tmp_path)) == ("contrato de eventos, config por subida; no como esta versión: "
                                               "ficheros de tracker por subida (no se lanza ninguna subida)")
    del contract["config"], contract["tracker_files"]
    (tmp_path / "contrato_eventos.json").write_text(json.dumps(contract), encoding="utf-8")
    assert uploadrr_contract(str(tmp_path)) == ("contrato de eventos; no como esta versión: config por subida, ficheros "
                                               "de tracker por subida (no se lanza ninguna subida)")
    assert uploadrr_contract(str(tmp_path / "none")) == uploadrr_contract(None) == "sin contrato de eventos (versión antigua)"
