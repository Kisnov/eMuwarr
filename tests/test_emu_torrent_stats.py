"""Las estadísticas de eMuwarez de una subida: id de la ficha, caché, fallos y que la clave no salga."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.integrations import emu
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import emu_torrent_stats as ets
from emuwarez_uploadrr.services.emu_torrent_stats import estadisticas_de_la_subida, id_de_la_ficha
from emuwarez_uploadrr.services.settings import set_setting

# Lo que devuelve UNIT3D (TorrentResource): los contadores van en `attributes`.
TORRENTE = {"type": "torrent", "id": "321", "attributes": {
    "seeders": 7, "leechers": 2, "times_completed": 15, "freeleech": "50%", "double_upload": True}}


@pytest.fixture
def conn():
    ets.olvidar_cache()
    c = connect(db_path())
    init_db(c)
    set_setting(c, "emu.api_key", "clave-secreta")
    c.commit()
    yield c
    c.close()
    ets.olvidar_cache()


def _subida(conn, *, estado="completed", ficha="https://emu-warez.com/torrents/321"):
    cur = conn.execute("INSERT INTO upload_jobs (title, path, status, result_tracker) VALUES ('Peli', '/x', ?, ?)", (estado, ficha))
    conn.commit()
    return cur.lastrowid


@pytest.fixture
def llamadas(monkeypatch):
    hechas: list[tuple] = []

    def falso(api_key, torrent_id, base_url=None, **kw):
        hechas.append((api_key, torrent_id))
        return dict(TORRENTE["attributes"])

    monkeypatch.setattr(ets, "emu_get_torrent", falso)
    return hechas


@pytest.mark.parametrize("url,esperado", [
    ("https://emu-warez.com/torrents/321", 321),
    ("https://emu-warez.com/torrents/321?hash=abc", 321),
    ("https://emu-warez.com/torrents/321/", 321),
    ("https://emu-warez.com/torrents/similar/1.5", None),
    ("https://emu-warez.com/torrents", None),
    ("", None), (None, None),
])
def test_id_de_la_ficha(url, esperado):
    assert id_de_la_ficha(url) == esperado


def test_emu_get_torrent_pide_api_torrents_id_y_devuelve_los_atributos(monkeypatch):
    urls = []
    monkeypatch.setattr(emu, "request_json", lambda method, url, headers, **kw: urls.append((url, headers["Authorization"]))
                        or dict(TORRENTE))
    assert emu.emu_get_torrent("k", 321)["seeders"] == 7
    assert urls == [("https://emu-warez.com/api/torrents/321", "Bearer k")]


def test_emu_get_torrent_tambien_lee_el_envoltorio_data(monkeypatch):
    """Como lo lee Uploadrr (--solo-cliente): el mismo cliente_unit3d.atributos_torrent."""
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {"data": dict(TORRENTE)})
    assert emu.emu_get_torrent("k", 321)["seeders"] == 7


def test_emu_va_con_el_user_agent_de_emuwarr(http_falso):
    from emuwarez_uploadrr import __version__
    from tests.http_falso import respuesta
    http_falso.responde(respuesta(200, json=TORRENTE))
    emu.emu_get_torrent("k", 321)
    assert http_falso.ultima.headers["User-Agent"] == f"emuwarr/{__version__}"
    assert http_falso.ultima.headers["Accept"] == "application/json"


def test_las_estadisticas_se_resumen_y_se_guardan_cinco_minutos(conn, llamadas):
    job = _subida(conn)
    primera = estadisticas_de_la_subida(conn, job)
    assert primera["aplica"] and primera["disponible"]
    assert (primera["seeders"], primera["leechers"], primera["completadas"]) == (7, 2, 15)
    assert primera["freeleech"] == "50%" and primera["doble_subida"] is True
    estadisticas_de_la_subida(conn, job)
    assert llamadas == [("clave-secreta", 321)]
    estadisticas_de_la_subida(conn, job, refrescar=True)
    assert len(llamadas) == 1  # «Actualizar» right after reading doesn't ask again


def test_actualizar_pide_otra_vez_pasado_el_minimo(conn, llamadas, monkeypatch):
    reloj = {"ahora": 1000.0}
    monkeypatch.setattr(ets.time, "monotonic", lambda: reloj["ahora"])
    job = _subida(conn)
    estadisticas_de_la_subida(conn, job)
    reloj["ahora"] += ets.REFRESCO_MINIMO - 1
    estadisticas_de_la_subida(conn, job, refrescar=True)
    assert len(llamadas) == 1
    reloj["ahora"] += 2
    estadisticas_de_la_subida(conn, job, refrescar=True)
    assert len(llamadas) == 2


def test_sin_ficha_o_sin_completar_no_aplica_y_no_llama(conn, llamadas):
    assert estadisticas_de_la_subida(conn, _subida(conn, estado="failed"))["aplica"] is False
    assert estadisticas_de_la_subida(conn, _subida(conn, ficha=None))["aplica"] is False
    assert estadisticas_de_la_subida(conn, 9999)["aplica"] is False
    assert llamadas == []


def test_sin_clave_dice_que_falta_y_no_llama(conn, llamadas):
    set_setting(conn, "emu.api_key", "")
    conn.commit()
    datos = estadisticas_de_la_subida(conn, _subida(conn))
    assert datos["aplica"] and not datos["configurado"] and not datos["disponible"]
    assert "API key" in datos["mensaje"] and llamadas == []


def test_un_fallo_del_tracker_no_es_un_error_y_se_recuerda_poco(conn, monkeypatch):
    intentos = []

    def falla(api_key, torrent_id, base_url=None, **kw):
        intentos.append(1)
        raise IntegrationError("eMuwarez no responde")

    monkeypatch.setattr(ets, "emu_get_torrent", falla)
    job = _subida(conn)
    datos = estadisticas_de_la_subida(conn, job)
    assert datos["aplica"] and datos["configurado"] and not datos["disponible"]
    assert datos["mensaje"] == "eMuwarez no responde"
    estadisticas_de_la_subida(conn, job)
    assert len(intentos) == 1


def test_la_respuesta_no_lleva_la_clave(conn, llamadas):
    assert "clave-secreta" not in str(estadisticas_de_la_subida(conn, _subida(conn)))


def test_el_endpoint_da_404_sin_ficha_y_200_con_ella(client, auth_headers, conn, llamadas):
    assert client.get("/api/uploads/12345/tracker-stats").status_code in (401, 403)
    assert client.get("/api/uploads/12345/tracker-stats", headers=auth_headers).status_code == 404
    job = _subida(conn)
    r = client.get(f"/api/uploads/{job}/tracker-stats", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["completadas"] == 15 and "clave-secreta" not in r.text


def test_un_404_es_que_eMuwarez_aun_no_la_ensena(conn, monkeypatch):
    """Pendiente de moderación: eMuwarez no la da hasta que la aprueban. No es un fallo del tracker."""
    def no_esta(api_key, torrent_id, base_url=None, **kw):
        raise IntegrationError("eMuwarez: HTTP 404", status=404)

    monkeypatch.setattr(ets, "emu_get_torrent", no_esta)
    datos = estadisticas_de_la_subida(conn, _subida(conn))
    assert datos["aplica"] and not datos["disponible"] and datos["pendiente_moderacion"] is True
    assert "pendiente de moderación" in datos["mensaje"] and "404" not in datos["mensaje"]


def test_una_subida_a_otro_tracker_se_pide_a_ese_tracker_con_su_clave(conn, monkeypatch):
    pedidos = []

    def falso(api_key, torrent_id, base_url=None, **kw):
        pedidos.append((api_key, torrent_id, base_url, kw["tracker"]))
        return dict(TORRENTE["attributes"])

    monkeypatch.setattr(ets, "emu_get_torrent", falso)
    job = conn.execute("INSERT INTO upload_jobs (title, path, status, result_tracker, tracker) "
                       "VALUES ('Peli', '/x', 'completed', 'https://nobs.rawsmoke.net/torrents/55', 'nobs')").lastrowid
    conn.commit()
    assert estadisticas_de_la_subida(conn, job)["mensaje"] == "Falta la API key de N.O.B.S en Configuración."
    set_setting(conn, "nobs.api_key", "clave-nobs")
    conn.commit()
    assert estadisticas_de_la_subida(conn, job)["disponible"] is True
    assert pedidos == [("clave-nobs", 55, "https://nobs.rawsmoke.net", "NOBS")]


def test_la_misma_clave_y_el_mismo_id_en_dos_trackers_no_comparten_cache(conn, monkeypatch):
    pedidos = []

    def falso(api_key, torrent_id, base_url=None, **kw):
        pedidos.append(kw["tracker"])
        return dict(TORRENTE["attributes"])

    monkeypatch.setattr(ets, "emu_get_torrent", falso)
    set_setting(conn, "emu.api_key", "misma")
    set_setting(conn, "nobs.api_key", "misma")
    emu = _subida(conn, ficha="https://emu-warez.com/torrents/55")
    nobs = conn.execute("INSERT INTO upload_jobs (title, path, status, result_tracker, tracker) "
                        "VALUES ('Peli', '/x', 'completed', 'https://nobs.rawsmoke.net/torrents/55', 'nobs')").lastrowid
    conn.commit()
    estadisticas_de_la_subida(conn, emu)
    estadisticas_de_la_subida(conn, nobs)
    assert pedidos == ["EMU", "NOBS"]


def test_dos_actualizar_a_la_vez_hacen_una_sola_llamada(conn, monkeypatch):
    import threading
    import time

    job = _subida(conn)
    dentro, suelta, hechas = threading.Event(), threading.Event(), []

    def lento(api_key, torrent_id, base_url=None, **kw):
        hechas.append(torrent_id)
        dentro.set()
        suelta.wait(5)
        return dict(TORRENTE["attributes"])

    monkeypatch.setattr(ets, "emu_get_torrent", lento)

    def actualizar():
        c = connect(db_path())
        try:
            estadisticas_de_la_subida(c, job, refrescar=True)
        finally:
            c.close()

    hilos = [threading.Thread(target=actualizar) for _ in range(2)]
    hilos[0].start()
    assert dentro.wait(5)
    hilos[1].start()
    time.sleep(0.2)  # the second one is waiting for the first, not asking the tracker itself
    suelta.set()
    for hilo in hilos:
        hilo.join(5)
    assert hechas == [321]
