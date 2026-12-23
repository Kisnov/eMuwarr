"""El catálogo de cada tracker con clave (N.O.B.S, Milnueve) junto al de eMuwarez: se lee con su cupo de la API, se
guarda con su `tracker` y la comparación del asistente lo lee por tracker; las columnas de la biblioteca siguen siendo
de eMuwarez."""
from __future__ import annotations

import json
import time

import pytest

from emuwarez_uploadrr.database import connect, db_path, get_state, init_db
from emuwarez_uploadrr.integrations import limitador_compartido as lc
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.integrations.emu_limitador import Limitador
from emuwarez_uploadrr.services import emu_catalog as ec
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.services.trackers import EMU, NOBS


@pytest.fixture
def db_conn(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    set_setting(conn, "emu.api_key", "KEY-EMU")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def descargas(monkeypatch):
    """Lo que devuelve cada tracker (por su nombre en el limitador) y con qué se le llamó."""
    class Falsa:
        torrents: dict[str, list] = {}
        llamadas: list[dict] = []
        fallo: dict[str, Exception] = {}

    Falsa.torrents, Falsa.llamadas, Falsa.fallo = {}, [], {}

    def conexion(api_key, base_url=None, *, interactiva=True, tracker="EMU"):
        if tracker in Falsa.fallo:
            raise Falsa.fallo[tracker]
        return {"data": []}

    def descarga(api_key, base_url=None, progress=None, stop_after_id=None, tracker="EMU", **kw):
        Falsa.llamadas.append({"api_key": api_key, "base_url": base_url, "tracker": tracker})
        return Falsa.torrents.get(tracker, [])

    monkeypatch.setattr(ec.emu, "emu_test_connection", conexion)
    monkeypatch.setattr(ec.emu, "emu_fetch_all_torrents", descarga)
    return Falsa


def _peli(tid, tmdb, resolution="1080p"):
    return {"id": tid, "attributes": {"name": f"Peli (2020) {resolution} WEB-DL", "category": "Películas",
                                      "tmdb_id": tmdb, "resolution": resolution, "type": "WEB-DL"}}


def _pelicula(conn, tmdb):
    item = conn.execute("INSERT INTO library_items(item_type, title, tmdb_id, resolution, source, local_status) "
                        "VALUES ('movie', 'Peli', ?, '1080p', 'WEB-DL', 'Disponible')", (tmdb,)).lastrowid
    conn.commit()
    return item


def test_el_catalogo_de_otro_tracker_va_con_su_clave_su_url_y_su_cupo(db_conn, descargas):
    set_setting(db_conn, "nobs.api_key", "KEY-NOBS")
    item = _pelicula(db_conn, "7")
    descargas.torrents = {"EMU": [_peli(1, 7)], "NOBS": [_peli(1, 7, "2160p"), _peli(2, 8)]}
    ec.sync_emu_catalog(db_conn, force=True, mode="full")
    marcas = {k: get_state(db_conn, k) for k in (ec.SYNC_STATE_KEY, ec.FULL_SYNC_STATE_KEY)}

    r = ec.sync_emu_catalog(db_conn, force=True, mode="incremental", tracker=NOBS)

    assert r["torrents"] == 2 and r["incremental"] is False  # sin nada suyo guardado, la primera es completa
    assert descargas.llamadas[-1] == {"api_key": "KEY-NOBS", "base_url": NOBS.url, "tracker": "NOBS"}
    por_tracker = dict(db_conn.execute("SELECT tracker, COUNT(*) FROM emu_catalog GROUP BY tracker").fetchall())
    assert por_tracker == {"emu": 1, "nobs": 2}
    assert get_state(db_conn, f"{ec.MAX_ID_STATE_KEY}.nobs") == "2"
    assert get_state(db_conn, f"{ec.SYNC_COMPLETED_STATE_KEY}.nobs")
    # La biblioteca y los límites de la tanda siguen siendo los de eMuwarez.
    assert db_conn.execute("SELECT emu_in_catalog FROM library_items WHERE id = ?", (item,)).fetchone()[0] == 1
    assert {k: get_state(db_conn, k) for k in marcas} == marcas


def test_la_comparacion_lee_el_catalogo_del_tracker_pedido(db_conn, descargas):
    set_setting(db_conn, "nobs.api_key", "KEY-NOBS")
    item = _pelicula(db_conn, "7")
    descargas.torrents = {"EMU": [_peli(1, 7)], "NOBS": [_peli(5, 7, "2160p")]}
    ec.sync_emu_catalog(db_conn, force=True, mode="full")

    sin_leer = ec.get_item_comparison(db_conn, item, tracker=NOBS)
    assert sin_leer == {"available": False, "matches": [],
                        "message": "Sincroniza el catálogo de N.O.B.S para ver la comparación."}

    ec.sync_emu_catalog(db_conn, force=True, tracker=NOBS)
    emu, nobs = (ec.get_item_comparison(db_conn, item, tracker=t) for t in (EMU, NOBS))
    assert [(m["resolution"], m["veredicto"]) for m in emu["matches"]] == [("1080p", "igual")]
    assert [(m["resolution"], m["veredicto"]) for m in nobs["matches"]] == [("2160p", "peor")]
    assert nobs["synced_at"] == get_state(db_conn, f"{ec.SYNC_COMPLETED_STATE_KEY}.nobs")


def _esperar_fin(plazo=5.0):
    limite = time.monotonic() + plazo
    while not ec.get_sync_progress()["done"] and time.monotonic() < limite:
        time.sleep(0.02)


@pytest.fixture
def progreso_limpio(monkeypatch):
    monkeypatch.setattr(ec, "publish", lambda *a, **kw: None)
    ec._set_progress(active=False, done=False, error=None, phase="")
    yield
    ec._set_progress(active=False, done=False, error=None, phase="")


def test_la_tanda_lee_emuwarez_y_luego_los_trackers_con_clave(db_conn, descargas, progreso_limpio):
    set_setting(db_conn, "mnv.api_key", "KEY-MNV")  # N.O.B.S sin clave: no se lee
    db_conn.commit()
    descargas.torrents = {"EMU": [_peli(1, 7)]}
    descargas.fallo = {"MNV": IntegrationError("no responde")}

    assert ec.start_emu_sync_background(mode="full") == {"status": "started"}
    _esperar_fin()

    assert [c["tracker"] for c in descargas.llamadas] == ["EMU"]  # Milnueve falló al conectar
    progreso = ec.get_sync_progress()
    assert progreso["error"] is None and progreso["error_otros"].startswith("Milnueve: no responde")
    assert (progreso["torrents"], progreso["trackers_read"], progreso["tracker"]) == (1, 1, "emu")
    # Lo de eMuwarez vale: su fallo no deshace la marca de la tanda.
    conn = connect(db_path())
    try:
        assert get_state(conn, ec.SYNC_COMPLETED_STATE_KEY) and get_state(conn, ec.FULL_SYNC_STATE_KEY)
    finally:
        conn.close()


def test_the_bar_names_the_tracker_being_read(db_conn, descargas, progreso_limpio, monkeypatch):
    set_setting(db_conn, "nobs.api_key", "KEY-NOBS")
    set_setting(db_conn, "mnv.api_key", "KEY-MNV")
    db_conn.commit()
    descargas.torrents = {"EMU": [_peli(1, 7), _peli(2, 8)], "NOBS": [_peli(3, 7)], "MNV": [_peli(4, 7)]}
    vistos = []
    descarga = ec.emu.emu_fetch_all_torrents

    def mirando(*a, **kw):
        p = ec.get_sync_progress()
        vistos.append((p["tracker"], p["tracker_nombre"], p["tracker_n"], p["trackers_total"], p["torrents"]))
        return descarga(*a, **kw)

    monkeypatch.setattr(ec.emu, "emu_fetch_all_torrents", mirando)
    ec.start_emu_sync_background(mode="full")
    _esperar_fin()

    # Each tracker's count starts from zero, not from the previous one's.
    assert vistos == [("emu", "eMuwarez", 1, 3, 0), ("nobs", "N.O.B.S", 2, 3, 0), ("mnv", "Milnueve", 3, 3, 0)]
    progreso = ec.get_sync_progress()
    assert (progreso["trackers_read"], progreso["torrents"]) == (3, 4)  # the end notice counts them all


def test_without_eMuwarez_key_the_run_reads_the_other_trackers(db_conn, descargas, progreso_limpio):
    set_setting(db_conn, "emu.api_key", "")
    set_setting(db_conn, "nobs.api_key", "KEY-NOBS")
    db_conn.commit()
    descargas.torrents = {"NOBS": [_peli(3, 7)]}
    assert ec.start_emu_sync_background(mode="full") == {"status": "started"}
    _esperar_fin()

    assert [c["tracker"] for c in descargas.llamadas] == ["NOBS"]
    p = ec.get_sync_progress()
    assert (p["error"], p["error_otros"], p["tracker_nombre"], p["torrents"], p["tracker_n"], p["trackers_total"]) == (
        None, None, "N.O.B.S", 1, 1, 1)
    assert ec.seconds_until_next_sync(db_conn, "full") > 0  # it was read: the day counts


def test_when_emuwarez_fails_the_others_are_read_and_the_run_is_not_a_failure(db_conn, descargas, progreso_limpio):
    set_setting(db_conn, "nobs.api_key", "KEY-NOBS")
    db_conn.commit()
    descargas.torrents = {"NOBS": [_peli(3, 7)]}
    descargas.fallo = {"EMU": IntegrationError("no responde")}
    ec.start_emu_sync_background(mode="full")
    _esperar_fin()

    p = ec.get_sync_progress()
    assert p["error"] is None and p["error_otros"].startswith("eMuwarez: no responde")
    assert (p["tracker"], p["torrents"], p["trackers_read"]) == ("nobs", 1, 1)
    assert ec.seconds_until_next_sync(db_conn, "full") > 0


def test_a_tracker_keyed_during_the_run_is_read_too(db_conn, descargas, progreso_limpio, monkeypatch):
    descargas.torrents = {"EMU": [_peli(1, 7)], "NOBS": [_peli(3, 7)]}
    vistos = []
    descarga = ec.emu.emu_fetch_all_torrents

    def mirando(*a, **kw):
        p = ec.get_sync_progress()
        vistos.append((p["tracker"], p["tracker_n"], p["trackers_total"]))
        if kw.get("tracker") == "EMU":  # the key is saved while eMuwarez is being read
            conn = connect(db_path())
            set_setting(conn, "nobs.api_key", "KEY-NOBS")
            conn.commit()
            conn.close()
        return descarga(*a, **kw)

    monkeypatch.setattr(ec.emu, "emu_fetch_all_torrents", mirando)
    ec.start_emu_sync_background(mode="full")
    _esperar_fin()

    assert vistos == [("emu", 1, 1), ("nobs", 2, 2)]


def test_new_only_rereads_a_margin_and_counts_only_past_the_known_id(db_conn, descargas, monkeypatch):
    descargas.torrents = {"EMU": [_peli(1, 7)]}
    ec.sync_emu_catalog(db_conn, force=True, mode="full")
    vistas = {}
    descarga = ec.emu.emu_fetch_all_torrents

    def mirando(*a, **kw):
        vistas.update(kw)
        return descarga(*a, **kw)

    monkeypatch.setattr(ec.emu, "emu_fetch_all_torrents", mirando)
    descargas.torrents = {"EMU": [_peli(3, 8), _peli(2, 9), _peli(1, 7)]}  # 3 and 2 are new, 1 already known
    r = ec.sync_emu_catalog(db_conn, force=True, mode="incremental")

    assert (vistas["stop_after_id"], vistas["extra_pages"]) == (1, ec.INCREMENTAL_EXTRA_PAGES)
    assert (r["incremental"], r["torrents"]) == (True, 2)
    # One approved late sits below the known id (3): the margin brings it, and it counts as new.
    descargas.torrents = {"EMU": [_peli(5, 8), _peli(3, 8), _peli(2, 9), _peli(4, 6)]}
    r = ec.sync_emu_catalog(db_conn, force=True, mode="incremental")
    assert r["torrents"] == 2
    assert db_conn.execute("SELECT COUNT(*) FROM emu_catalog WHERE tracker = 'emu'").fetchone()[0] == 5


def test_a_catalog_stored_without_its_highest_id_is_not_walked_whole_again(db_conn, descargas):
    """Rows from before the max-id bookkeeping give the baseline: an «only new» read stays one."""
    from emuwarez_uploadrr.database import set_state
    descargas.torrents = {"EMU": [_peli(2, 8), _peli(1, 7)]}
    ec.sync_emu_catalog(db_conn, force=True, mode="full")
    set_state(db_conn, ec._clave(ec.MAX_ID_STATE_KEY, ec.EMU), "")
    db_conn.commit()
    descargas.torrents = {"EMU": [_peli(3, 9), _peli(2, 8), _peli(1, 7)]}
    r = ec.sync_emu_catalog(db_conn, force=True, mode="incremental")
    assert (r["incremental"], r["torrents"]) == (True, 1)


def test_la_ruta_de_la_comparacion_valida_el_tracker(client, auth_headers):
    assert client.get("/api/library/1/emu-comparison?tracker=xyz", headers=auth_headers).status_code == 422
    r = client.get("/api/library/1/emu-comparison?tracker=nobs", headers=auth_headers)
    assert r.status_code == 200 and r.json()["available"] is False


@pytest.mark.skipif(lc.fcntl is None, reason="sin fcntl no hay límite entre procesos")
def test_las_peticiones_a_otro_tracker_cuentan_en_su_fichero(tmp_path):
    """El mismo fichero que usa Uploadrr al subir a N.O.B.S con esa clave."""
    directorio = tmp_path / "limitador"
    Limitador(directorio=lambda: directorio).esperar_turno("KEY-NOBS", tracker="NOBS")
    assert len(json.loads(lc.ruta(directorio, "NOBS", "KEY-NOBS").read_text())["marcas"]) == 1
    assert not lc.ruta(directorio, "EMU", "KEY-NOBS").exists()


def test_las_categorias_de_series_de_los_otros_trackers_son_de_series():
    """N.O.B.S llama «TV» a las series: un pack sin temporada en el nombre no es una película con el mismo tmdb."""
    fila = {"category": "TV", "name": "Chernobyl (2019) 1080p WEB-DL", "season_number": None, "tracker": "nobs"}
    assert ec._is_series(fila) and not ec._is_series({**fila, "category": "Movies"})


def test_series_categories_are_each_trackers_own():
    """InfinityHD's «Anime» is series only; Lat-Team's takes films too: an anime film there is still a film."""
    fila = {"category": "Anime", "name": "Akira (1988) 1080p BluRay", "season_number": None, "tracker": "lt"}
    assert not ec._is_series(fila)
    assert ec._is_series({**fila, "tracker": "ihd"})
    assert ec._is_series({**fila, "name": "Cowboy Bebop S01 1080p BluRay"})


def test_series_categories_take_tokens_in_any_case(monkeypatch):
    """Uploadrr upper-cases the tokens, so the app must not depend on their case either."""
    import json
    from emuwarez_uploadrr.integrations import emu
    tabla = {"categories": [{"id": 2, "label": "Shows", "tokens": ["TV"]}, {"id": 3, "label": "Mixta", "tokens": ["TV_ANIME", "movie"]}],
             "types": [], "resolutions": []}
    monkeypatch.setattr(emu, "files_as_read", lambda: {"X.json": json.dumps(tabla).encode("utf-8")})
    monkeypatch.delitem(emu._ETIQUETAS_OTROS, "X", raising=False)
    assert emu.categorias_de_serie(["X"]) == {"Shows"}
