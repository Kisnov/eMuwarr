"""Request notices on Discord/Telegram: a «Subir» link that opens the wizard, and the optional daily digest.

Nothing here talks to a tracker or to Discord/Telegram: `emu_fetch_all_pages` returns what each tracker would, and the
outgoing messages are caught where they would be sent."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.services import notification_center as nc
from emuwarez_uploadrr.services import request_digest as resumen
from emuwarez_uploadrr.services import requests as reqs
from emuwarez_uploadrr.services.settings import set_setting

APP = "http://nas.local:8080"


def _fila(id_, nombre, tmdb):
    return {"id": id_, "name": nombre, "category_id": 1, "tmdb": tmdb, "status": "unfilled", "bounty": "10.00",
            "created": "2025-01-01T00:00:00+00:00"}


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "emu.api_key", "clave-emu")
    set_setting(conn, "nobs.api_key", "clave-nobs")
    set_setting(conn, "notify.telegram.enabled", "true")
    set_setting(conn, "notify.telegram.bot_token", "token")
    set_setting(conn, "notify.telegram.chat_id", "1")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def enviados(monkeypatch):
    """The messages that would go to Telegram, in order."""
    mensajes: list[str] = []
    monkeypatch.setattr(nc, "send_telegram", lambda token, chat, message, poster_url=None: (
        mensajes.append(message) or {"ok": True}))
    monkeypatch.setattr(nc, "send_discord", lambda *a, **k: pytest.fail("Discord is off"))
    return mensajes


@pytest.fixture
def trackers(monkeypatch):
    respuestas: dict = {"EMU": ([], 0), "NOBS": ([], 0)}
    monkeypatch.setattr(reqs.emu, "emu_fetch_all_pages",
                        lambda api_key, base_url=None, progress=None, tracker="EMU", nombre="eMuwarez": respuestas[tracker])
    return respuestas


def _pelicula(conn, tmdb, titulo):
    conn.execute(
        "INSERT INTO library_items (item_type, title, year, tmdb_id, local_status, file_exists, nomenclature_status,"
        " prepared_path, resolution, source, audio_languages, has_spanish_ok, emu_in_catalog, emu_aportes)"
        " VALUES ('movie', ?, 2021, ?, 'Disponible', 1, 'Correcta', '/data/prepared/d.mkv', '1080p', 'WEB-DL',"
        " 'spa', 1, 0, '[]')", (titulo, str(tmdb)))
    conn.commit()


def _dos_peticiones_nuevas(conn, trackers):
    """A first sync sets the base (nothing is new without it); the second finds one request on each tracker that
    the library can fill."""
    reqs.sync_emu_requests(conn, force=True)
    _pelicula(conn, 500, "Dune")
    _pelicula(conn, 600, "Amelie")
    trackers["EMU"] = ([_fila(1, "Dune", 500)], 1)
    trackers["NOBS"] = ([_fila(7, "Amelie @everyone", 600)], 1)
    reqs.sync_emu_requests(conn, force=True)
    return {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM request_items")}


# --- eMuwarr's address --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("guardada, esperada", [
    ("", None),
    ("http://nas.local:8080/", "http://nas.local:8080"),
    ("  https://emuwarr.example.org/app/  ", "https://emuwarr.example.org/app"),
    ("nas.local:8080", None),
    ("http://usuario:clave@nas.local", None),
    # A path appended after a «?» or «#» would not be a path.
    ("https://emuwarr.example.org/app?x=1", None),
    ("https://emuwarr.example.org/#/", None),
])
def test_la_direccion_de_la_app_solo_vale_bien_formada(db_conn, guardada, esperada):
    set_setting(db_conn, "notify.app_url", guardada)
    assert nc.app_url(db_conn) == esperada
    assert nc.app_link(db_conn, "/requests") == (f"{esperada}/requests" if esperada else None)


def test_ajustes_guarda_y_valida_la_direccion_y_el_modo(client, auth_headers):
    def put(**datos):
        return client.put("/api/settings", json=datos, headers=auth_headers)

    from emuwarez_uploadrr.services.ajustes_registro import ERROR_URL_APP
    for mala in ("ftp://nas", "http://nas:8080/?x=1"):
        respuesta = put(notify_app_url=mala)
        assert (respuesta.status_code, respuesta.json()["detail"]) == (422, ERROR_URL_APP)
    assert put(notify_peticiones_modo="cada_hora").status_code == 422
    datos = put(notify_app_url=APP, notify_peticiones_modo="resumen").json()
    assert (datos["notify_app_url"], datos["notify_peticiones_modo"]) == (APP, "resumen")
    datos = client.get("/api/settings", headers=auth_headers).json()
    assert (datos["notify_app_url"], datos["notify_peticiones_modo"]) == (APP, "resumen")
    # Emptied, the notices go without a link.
    assert put(notify_app_url="").json()["notify_app_url"] in (None, "")


# --- As they happen -----------------------------------------------------------------------------------------------

def test_al_momento_cada_aviso_lleva_su_enlace_para_subir(db_conn, trackers, enviados):
    set_setting(db_conn, "notify.app_url", APP + "/")
    db_conn.commit()
    ids = _dos_peticiones_nuevas(db_conn, trackers)
    dune, amelie = ids["Dune"], ids["Amelie @everyone"]
    compatibles = [m for m in enviados if "Contenido compatible" in m]
    assert sorted(m.splitlines()[-1] for m in compatibles) == sorted(
        f"⬆️ Subir: {APP}/requests/{i}?subir=1" for i in (dune, amelie))
    [nuevas] = [m for m in enviados if "Peticiones nuevas listas para subir" in m]
    assert f"⬆️ «Dune»: {APP}/requests/{dune}?subir=1" in nuevas
    # A title any user wrote doesn't ping the whole Discord channel, in the link line either.
    assert f"⬆️ «Amelie @\u200beveryone»: {APP}/requests/{amelie}?subir=1" in nuevas
    # The bell keeps its own relative links: the full address is only for outside.
    assert all(APP not in (n["body"] or "") + (n["link"] or "") for n in nc.list_notifications(db_conn, limit=50))


def test_sin_la_direccion_los_avisos_no_llevan_enlace(db_conn, trackers, enviados):
    _dos_peticiones_nuevas(db_conn, trackers)
    assert enviados and not any("subir=1" in m for m in enviados)


# --- Daily digest -------------------------------------------------------------------------------------------------

def test_con_resumen_la_campana_avisa_y_fuera_solo_el_resumen(db_conn, trackers, enviados):
    set_setting(db_conn, "notify.app_url", APP)
    set_setting(db_conn, "notify.peticiones.modo", "resumen")
    db_conn.commit()
    ids = _dos_peticiones_nuevas(db_conn, trackers)
    assert enviados == []
    tipos = {n["event_type"] for n in nc.list_notifications(db_conn, limit=50)}
    assert {"request_match_found", "request_new_ready"} <= tipos

    assert resumen.enviar_resumen(db_conn) == ("completed", "Resumen enviado con 2 peticiones")
    [mensaje] = enviados
    assert mensaje == "\n".join([
        "📢 Resumen de peticiones",
        "Puedes rellenar 2 peticiones:",
        f"• «Dune»\n  ⬆️ {APP}/requests/{ids['Dune']}?subir=1",
        f"• «Amelie @\u200beveryone» (N.O.B.S)\n  ⬆️ {APP}/requests/{ids['Amelie @everyone']}?subir=1",
        f"Todas en Peticiones: {APP}/requests",
    ])

    # Sent once: the next day has nothing new to say.
    assert resumen.enviar_resumen(db_conn) == ("completed", "No hay peticiones nuevas que resumir")
    assert len(enviados) == 1


def test_el_resumen_deja_fuera_las_que_ya_no_se_pueden_rellenar(db_conn, trackers, enviados):
    set_setting(db_conn, "notify.peticiones.modo", "resumen")
    db_conn.commit()
    ids = _dos_peticiones_nuevas(db_conn, trackers)
    # Dune's request was closed on the tracker (the sync deletes it); Amelie's copy is gone from the library.
    db_conn.execute("DELETE FROM request_items WHERE id = ?", (ids["Dune"],))
    db_conn.execute("DELETE FROM request_matches WHERE request_item_id = ?", (ids["Amelie @everyone"],))
    db_conn.commit()
    assert resumen.enviar_resumen(db_conn) == (
        "completed", "Ninguna de las peticiones apuntadas se puede rellenar ya")
    assert enviados == []


def test_el_resumen_va_a_los_canales_con_algun_aviso_de_peticiones(db_conn, enviados, monkeypatch):
    set_setting(db_conn, "notify.peticiones.modo", "resumen")
    resumen.apuntar(db_conn, [1])
    db_conn.execute("INSERT INTO request_items (id, tracker, emu_id, title) VALUES (1, 'emu', '1', 'Dune')")
    db_conn.commit()
    # Telegram sends only «Petición nueva lista para subir»: the digest goes there too.
    set_setting(db_conn, "notify.telegram.events", "request_new_ready")
    db_conn.commit()
    monkeypatch.setattr(reqs, "_compatible_request_ids", lambda conn, **_: {1})
    resumen.enviar_resumen(db_conn)
    assert len(enviados) == 1 and "«Dune»" in enviados[0]
    # A channel with neither selected doesn't get it.
    set_setting(db_conn, "notify.telegram.events", "upload_failed")
    db_conn.commit()
    resumen.apuntar(db_conn, [1])
    resumen.enviar_resumen(db_conn)
    assert len(enviados) == 1


def test_lo_apuntado_no_se_repite_y_tiene_tope(db_conn, monkeypatch):
    monkeypatch.setattr(resumen, "MAX_PENDIENTES", 3)
    resumen.apuntar(db_conn, [1, 2])
    resumen.apuntar(db_conn, [2, 3, 4])
    from emuwarez_uploadrr.database import get_state
    assert json.loads(get_state(db_conn, resumen.PENDIENTES_KEY)) == [2, 3, 4]


def test_el_resumen_es_una_tarea_diaria(db_conn):
    from emuwarez_uploadrr.services import scheduler
    tarea = scheduler.get_scheduled_task(db_conn, scheduler.TASK_RESUMEN_PETICIONES)
    assert (tarea["interval_minutes"], tarea["run_at"]) == (1440, "10:00")
    assert scheduler.TASK_RESUMEN_PETICIONES in scheduler._EXECUTORS


def test_un_resumen_largo_cabe_en_un_mensaje_de_discord(db_conn, enviados, monkeypatch):
    """A long address and long titles drop whole lines (with «Y N más»), never past Discord's 2000 characters."""
    larga = "https://" + "a" * 200 + ".example.org"
    set_setting(db_conn, "notify.app_url", larga)
    set_setting(db_conn, "notify.peticiones.modo", "resumen")
    for i in range(1, 13):
        db_conn.execute("INSERT INTO request_items (id, tracker, emu_id, title) VALUES (?, 'emu', ?, ?)",
                        (i, str(i), "T" * 150))
    db_conn.commit()
    monkeypatch.setattr(reqs, "_compatible_request_ids", lambda conn, **_: set(range(1, 13)))
    resumen.apuntar(db_conn, range(1, 13))
    resumen.enviar_resumen(db_conn)
    [mensaje] = enviados
    assert len(mensaje) <= resumen.MAX_CARACTERES
    assert "Y " in mensaje and mensaje.endswith(f"Todas en Peticiones: {larga}/requests")
    assert "T" * 150 not in mensaje  # titles are shortened


def test_discord_recorta_un_mensaje_demasiado_largo(monkeypatch):
    from emuwarez_uploadrr.services import notifications
    enviado = {}

    class Respuesta:
        status_code = 204

    monkeypatch.setattr(notifications.http_cliente, "pedir",
                        lambda metodo, url, cabeceras, contenido, timeout, **_: enviado.update(json.loads(contenido)) or Respuesta())
    assert notifications.send_discord("https://discord.com/api/webhooks/1/x", "a" * 2500)["ok"]
    assert len(enviado["content"]) == 2000


def test_volver_a_al_momento_descarta_lo_apuntado(db_conn, enviados):
    """Noted for a digest that no longer exists: dropped, not sent late."""
    resumen.apuntar(db_conn, [1])
    assert resumen.enviar_resumen(db_conn) == (
        "completed", "El resumen diario está desactivado (Ajustes → Notificaciones)")
    assert enviados == []
    set_setting(db_conn, "notify.peticiones.modo", "resumen")
    db_conn.commit()
    assert resumen.enviar_resumen(db_conn) == ("completed", "No hay peticiones nuevas que resumir")


def test_un_resumen_que_nadie_acepta_se_reintenta(db_conn, monkeypatch):
    set_setting(db_conn, "notify.peticiones.modo", "resumen")
    db_conn.execute("INSERT INTO request_items (id, tracker, emu_id, title) VALUES (1, 'emu', '1', 'Dune')")
    db_conn.commit()
    monkeypatch.setattr(reqs, "_compatible_request_ids", lambda conn, **_: {1})
    monkeypatch.setattr(nc, "send_telegram", lambda *a, **k: {"ok": False, "message": "caído"})
    resumen.apuntar(db_conn, [1])
    assert resumen.enviar_resumen(db_conn) == (
        "failed", "Discord y Telegram no aceptaron el resumen: se reintentará en el siguiente")
    enviados: list[str] = []
    monkeypatch.setattr(nc, "send_telegram", lambda token, chat, message, poster_url=None: (
        enviados.append(message) or {"ok": True}))
    assert resumen.enviar_resumen(db_conn) == ("completed", "Resumen enviado con 1 peticiones")
    assert "«Dune»" in enviados[0]
    # No channel with a request notice ticked: said, not claimed as sent.
    set_setting(db_conn, "notify.telegram.events", "upload_failed")
    db_conn.commit()
    resumen.apuntar(db_conn, [1])
    assert resumen.enviar_resumen(db_conn) == (
        "completed", "Ningún canal tiene marcado un aviso de peticiones: no se ha enviado")


def test_si_no_se_puede_apuntar_la_campana_avisa_igual(db_conn, monkeypatch):
    def bloqueada(conn):
        raise __import__("sqlite3").OperationalError("database is locked")
    monkeypatch.setattr(resumen, "_bloqueo", bloqueada)
    resumen.apuntar(db_conn, [1])  # logged, not raised
