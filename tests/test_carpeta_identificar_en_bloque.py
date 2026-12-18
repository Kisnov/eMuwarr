"""Manual folder, bulk identification: ids in folder/file names and .nfo files identify a title with no search, and
the TMDb work a scan leaves goes to the «identificar-carpetas» task, spread over passes. TMDb is fake."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.integrations import tmdb
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import library, media_info_service, scheduler
from emuwarez_uploadrr.services.instances import add_instance, get_instance
from emuwarez_uploadrr.services.library import carpeta
from emuwarez_uploadrr.services.settings import set_setting_canonical

MEDIA = {"video_codec": "H.264", "audio_codec": "EAC3", "audio_languages": "ESP / ENG", "subtitle_languages": "ESP"}
PELI_ID = "Oppenheimer (2023) {tmdb-872585}/Oppenheimer.2023.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO.mkv"
SERIE_ID = "Shogun (2024) [tvdbid-392573]/Season 01/Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv"


def test_ids_en_el_nombre_como_los_escriben_radarr_sonarr_y_jellyfin():
    assert carpeta.ids_en_nombre("Dune (2021) {tmdb-438631}/Dune.mkv") == {"tmdb": "438631"}
    assert carpeta.ids_en_nombre("Dune (2021) [tmdbid-438631]") == {"tmdb": "438631"}
    assert carpeta.ids_en_nombre("Dune (2021) {tmdbid=438631} {imdb-tt1160419}") == {"tmdb": "438631",
                                                                                   "imdb": "tt1160419"}
    assert carpeta.ids_en_nombre("Arcane [imdbid-TT11126994] {tvdb-371028}") == {"imdb": "tt11126994",
                                                                               "tvdb": "371028"}
    # An IMDb id without «tt», or a TMDb one with it, is not taken; nor a plain number in brackets.
    assert carpeta.ids_en_nombre("Peli {imdb-123} [tmdb-tt55] [2021] {edition-Director}") == {}
    # The outermost one wins.
    assert carpeta.ids_en_nombre("Saga {tmdb-1}/Peli {tmdb-2}.mkv") == {"tmdb": "1"}


def test_guessit_no_se_lleva_el_id_al_titulo():
    info = carpeta.analizar_nombre(PELI_ID)
    assert (info["titulo"], info["anio"], info["grupo"]) == ("Oppenheimer", 2023, "GRUPO")


def test_ids_en_el_nfo(tmp_path):
    kodi = tmp_path / "movie.nfo"
    kodi.write_text('<movie><uniqueid type="imdb" default="true">tt15398776</uniqueid>'
                    '<uniqueid type="tmdb">872585</uniqueid></movie>')
    assert carpeta.ids_en_nfo(str(kodi), "movie") == {"imdb": "tt15398776", "tmdb": "872585"}
    viejo = tmp_path / "tvshow.nfo"
    viejo.write_text("<tvshow><tvdbid>392573</tvdbid><imdb_id>tt2788316</imdb_id></tvshow>")
    assert carpeta.ids_en_nfo(str(viejo), "tv") == {"tvdb": "392573", "imdb": "tt2788316"}
    escena = tmp_path / "escena.nfo"
    escena.write_bytes("Ficha: https://www.themoviedb.org/tv/126308-shogun\nhttps://www.imdb.com/title/tt2788316/\n"
                       "\xff basura".encode("latin-1"))
    # A TMDb link counts only for its kind: TMDb numbers films and series apart.
    assert carpeta.ids_en_nfo(str(escena), "tv") == {"tmdb": "126308", "imdb": "tt2788316"}
    assert carpeta.ids_en_nfo(str(escena), "movie") == {"imdb": "tt2788316"}
    assert carpeta.ids_en_nfo(str(tmp_path / "no-existe.nfo"), "movie") == {}


@pytest.fixture
def lecturas(monkeypatch):
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda ruta: dict(MEDIA))


@pytest.fixture
def llamadas(monkeypatch):
    """Every fake TMDb call, in order."""
    hechas = []

    def buscar(kind, query, *, year=None, conn=None, **_):
        hechas.append(("search", kind, query))
        return [{"id": 999, "title": query, "name": query, "original_title": query, "original_name": query,
                 "release_date": f"{year or 2000}-01-01", "first_air_date": f"{year or 2000}-01-01"}]

    def detalles(kind, tmdb_id, **_):
        hechas.append(("details", kind, str(tmdb_id)))
        if str(tmdb_id) == "404":
            raise IntegrationError("TMDb no tiene la ficha", status=404)
        if kind == "movie":
            return {"id": int(tmdb_id), "title": "Oppenheimer", "original_title": "Oppenheimer",
                    "release_date": "2023-07-19", "imdb_id": "tt15398776"}
        return {"id": int(tmdb_id), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
                "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573},
                "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"}]}

    def buscar_id(external_id, source, **_):
        hechas.append(("find", source, external_id))
        if external_id == "392573":
            return {"movie_results": [], "tv_results": [{"id": 126308}]}
        return {"movie_results": [], "tv_results": []}

    monkeypatch.setattr(tmdb, "search", buscar)
    monkeypatch.setattr(tmdb, "get_details", detalles)
    monkeypatch.setattr(tmdb, "find", buscar_id)
    return hechas


@pytest.fixture
def raiz(tmp_path):
    return tmp_path / "manual"


@pytest.fixture
def conn(isolated_db, raiz):
    raiz.mkdir()
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    set_setting_canonical(c, "tmdb.api_key", "clave-tmdb")
    c.commit()
    yield c
    c.close()


def _crear(raiz, *rutas):
    for rel in rutas:
        fichero = raiz / rel
        fichero.parent.mkdir(parents=True, exist_ok=True)
        fichero.write_bytes(b"x" * 10)


def _instancia(conn, raiz):
    return get_instance(conn, add_instance(conn, "carpeta", "Manual", str(raiz), ""))


def _filas(conn):
    return {r["external_id"]: dict(r) for r in conn.execute("SELECT * FROM library_items")}


def _pasada(conn, **kw):
    return carpeta.identificar_pendientes(conn, pausa=0, **kw)


def test_un_id_en_el_nombre_identifica_sin_buscar(conn, raiz, lecturas, llamadas):
    _crear(raiz, PELI_ID, SERIE_ID)
    instancia = _instancia(conn, raiz)
    library.sync_instance(conn, instancia)
    # The scan doesn't search what has ids: the task's pass resolves them.
    assert llamadas == []
    assert carpeta.contar_pendientes(conn, instancia.id) == 2
    r = _pasada(conn)
    assert (r["estado"], r["identificadas"], r["propuestas"], r["quedan"]) == ("hecha", 2, 0, 0)
    assert ("details", "movie", "872585") in llamadas
    # A TVDB id goes through /find, then the details.
    assert ("find", "tvdb_id", "392573") in llamadas and ("details", "tv", "126308") in llamadas
    assert not any(c[0] == "search" for c in llamadas)
    filas = _filas(conn)
    peli = next(f for k, f in filas.items() if k.startswith("peli:"))
    assert (peli["tmdb_id"], peli["imdb_id"], peli["title"]) == ("872585", "tt15398776", "Oppenheimer")
    assert json.loads(peli["raw_json"])["identificacion"] == "id"
    capitulo = next(f for k, f in filas.items() if k.startswith("episode:"))
    assert capitulo["tmdb_id"] == "126308" and capitulo["title"] == "Shōgun S01E01"
    # The next scan keeps it and doesn't look again.
    llamadas.clear()
    library.sync_instance(conn, get_instance(conn, instancia.id))
    assert llamadas == [] and _pasada(conn)["estado"] == "nada"
    peli = _filas(conn)[peli["external_id"]]
    assert peli["tmdb_id"] == "872585" and json.loads(peli["raw_json"])["identificacion"] == "id"


def test_un_nfo_identifica_la_serie(conn, raiz, lecturas, llamadas):
    _crear(raiz, "Shogun/Season 1/Shogun.S01E01.1080p.WEB-DL.mkv")
    (raiz / "Shogun" / "tvshow.nfo").write_text('<tvshow><uniqueid type="tmdb">126308</uniqueid></tvshow>')
    library.sync_instance(conn, _instancia(conn, raiz))
    assert _pasada(conn)["identificadas"] == 1
    serie = next(f for k, f in _filas(conn).items() if k.startswith("serie:"))
    assert serie["tmdb_id"] == "126308" and serie["tvdb_id"] == "392573"


def test_un_nfo_suelto_en_la_carpeta_no_vale_para_todas_las_peliculas(conn, raiz, lecturas, llamadas):
    _crear(raiz, "Dune.2021.1080p.WEB-DL.mkv", "Oppenheimer.2023.1080p.WEB-DL.mkv")
    (raiz / "movie.nfo").write_text("<tmdbid>438631</tmdbid>")
    (raiz / "Oppenheimer.2023.1080p.WEB-DL.nfo").write_text("<tmdbid>872585</tmdbid>")
    library.sync_instance(conn, _instancia(conn, raiz))
    ids = {k: json.loads(f["raw_json"]).get("ids") for k, f in _filas(conn).items()}
    assert ids == {"peli:Dune.2021.1080p.WEB-DL.mkv": None,
                   "peli:Oppenheimer.2023.1080p.WEB-DL.mkv": {"tmdb": "872585"}}


def test_un_id_que_tmdb_no_tiene_pasa_a_buscar_por_el_titulo(conn, raiz, lecturas, llamadas):
    _crear(raiz, "Peli (2020) {tmdb-404}/Peli.2020.1080p.WEB-DL.mkv", "Otra (2021) {imdb-tt0000001}/Otra.2021.mkv")
    instancia = _instancia(conn, raiz)
    library.sync_instance(conn, instancia)
    r = _pasada(conn)
    assert (r["identificadas"], r["propuestas"], r["quedan"]) == (0, 2, 0)
    filas = _filas(conn)
    for fila in filas.values():
        raw = json.loads(fila["raw_json"])
        assert fila["tmdb_id"] is None and raw["ids_fallidos"] is True and raw["candidatos"]
    # The same ids are not tried again: the next scan searches nothing and resolves nothing.
    llamadas.clear()
    library.sync_instance(conn, get_instance(conn, instancia.id))
    assert llamadas == [] and _pasada(conn)["estado"] == "nada"
    assert all(json.loads(f["raw_json"])["ids_fallidos"] for f in _filas(conn).values())


def test_lo_confirmado_no_lo_pisa_un_id_del_nombre(conn, raiz, lecturas, llamadas):
    _crear(raiz, "Oppenheimer.2023.1080p.WEB-DL.mkv")
    instancia = _instancia(conn, raiz)
    library.sync_instance(conn, instancia)
    peli = next(iter(_filas(conn).values()))
    carpeta.identificar(conn, peli["id"], "872585", "movie")
    (raiz / "Oppenheimer.2023.1080p.WEB-DL.nfo").write_text("<tmdbid>111</tmdbid>")
    library.sync_instance(conn, get_instance(conn, instancia.id))
    assert _pasada(conn)["estado"] == "nada"
    peli = next(iter(_filas(conn).values()))
    assert peli["tmdb_id"] == "872585" and json.loads(peli["raw_json"])["identificacion"] == "usuario"


def test_miles_de_titulos_se_reparten_en_pasadas(conn, raiz, lecturas, llamadas, monkeypatch):
    monkeypatch.setattr(carpeta, "BUSQUEDAS_POR_ESCANEO", 3)
    _crear(raiz, *[f"Peli {n:03d} ({2000 + n % 20}).mkv" for n in range(30)])
    instancia = _instancia(conn, raiz)
    scheduler.set_task_interval(conn, scheduler.TASK_CARPETAS, 60)
    conn.execute("UPDATE scheduled_tasks SET next_run_at = '2999-01-01T00:00:00+00:00' WHERE task_key = ?",
                 (scheduler.TASK_CARPETAS,))
    conn.commit()
    library.sync_instance(conn, instancia)
    # The scan searched its few; the rest wait for the task, which the scan brought forward.
    assert sum(c[0] == "search" for c in llamadas) == 3
    assert carpeta.contar_pendientes(conn, instancia.id) == 27
    tarea = scheduler.get_scheduled_task(conn, scheduler.TASK_CARPETAS)
    assert tarea["next_run_at"] <= scheduler._now_iso()
    # A clock that runs out after ten titles: the pass stops there, and the next goes on.
    ahora = [0.0]

    def reloj():
        ahora[0] += 1
        return ahora[0]

    r = _pasada(conn, segundos=10.5, reloj=reloj)
    assert (r["propuestas"], r["quedan"]) == (10, 17)
    r = _pasada(conn)
    assert (r["propuestas"], r["quedan"]) == (17, 0)
    assert sum(c[0] == "search" for c in llamadas) == 30   # none searched twice


def test_tmdb_caido_para_la_pasada_sin_perder_lo_hecho(conn, raiz, lecturas, llamadas, monkeypatch):
    monkeypatch.setattr(carpeta, "BUSQUEDAS_POR_ESCANEO", 0)
    _crear(raiz, "Uno (2001).mkv", "Dos (2002).mkv", "Tres (2003).mkv")
    library.sync_instance(conn, _instancia(conn, raiz))
    real = tmdb.search
    veces = []

    def a_veces(*a, **k):
        veces.append(1)
        if len(veces) == 2:
            raise IntegrationError("Tiempo agotado")
        return real(*a, **k)

    monkeypatch.setattr(tmdb, "search", a_veces)
    r = _pasada(conn)
    assert (r["propuestas"], r["quedan"], r["error"]) == (1, 2, "Tiempo agotado")
    assert len(veces) == 2   # it stopped: no hammering a TMDb that fails


def test_la_tarea_sigue_en_el_siguiente_tick_mientras_quede(conn, raiz, lecturas, llamadas, monkeypatch):
    monkeypatch.setattr(carpeta, "BUSQUEDAS_POR_ESCANEO", 0)
    monkeypatch.setattr(carpeta, "PAUSA_ENTRE_TITULOS", 0)
    _crear(raiz, "Uno (2001).mkv", "Dos (2002).mkv")
    library.sync_instance(conn, _instancia(conn, raiz))
    monkeypatch.setattr(carpeta, "SEGUNDOS_POR_PASADA", 0)   # a pass that does nothing: work is left
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)
    assert r["status"] == "completed" and r["next_run_at"] <= scheduler._now_iso()
    monkeypatch.setattr(carpeta, "SEGUNDOS_POR_PASADA", 60)
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)
    assert r["status"] == "completed"
    assert r["summary"] == "0 identificados por su id, 2 con propuesta de TMDb; quedan 0 por buscar"
    assert r["next_run_at"] > scheduler._now_iso()   # done: back to its interval
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)
    assert r["summary"] == "No hay nada por identificar en las carpetas manuales"


def test_sin_clave_de_tmdb_la_tarea_no_llama(conn, raiz, lecturas, llamadas):
    _crear(raiz, PELI_ID)
    library.sync_instance(conn, _instancia(conn, raiz))
    set_setting_canonical(conn, "tmdb.api_key", "")
    conn.commit()
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)
    assert r["status"] == "skipped" and llamadas == []


def test_un_id_demasiado_largo_no_es_un_id(tmp_path):
    assert carpeta.ids_en_nombre("Peli {tmdb-1234567890} [imdbid-tt12345678901]") == {}
    nfo = tmp_path / "movie.nfo"
    nfo.write_text("<tmdbid>99999999999</tmdbid> https://www.themoviedb.org/movie/12345678901")
    assert carpeta.ids_en_nfo(str(nfo), "movie") == {}


def test_un_nfo_hecho_para_atascar_se_lee_deprisa(tmp_path):
    import time
    nfo = tmp_path / "movie.nfo"
    nfo.write_text("<uniqueid " * 25000)
    antes = time.monotonic()
    assert carpeta.ids_en_nfo(str(nfo), "movie") == {}
    assert time.monotonic() - antes < 2


def test_un_id_que_llega_despues_de_buscar_se_prueba(conn, raiz, lecturas, llamadas):
    _crear(raiz, "Oppenheimer.2023.1080p.WEB-DL.mkv")
    instancia = _instancia(conn, raiz)
    library.sync_instance(conn, instancia)
    assert carpeta.contar_pendientes(conn, instancia.id) == 0   # searched by name: a proposal is waiting
    (raiz / "Oppenheimer.2023.1080p.WEB-DL.nfo").write_text("<tmdbid>872585</tmdbid>")
    library.sync_instance(conn, get_instance(conn, instancia.id))
    assert carpeta.contar_pendientes(conn, instancia.id) == 1
    assert _pasada(conn)["identificadas"] == 1


def test_un_id_de_tmdb_viejo_no_tapa_uno_de_imdb_bueno(conn, raiz, lecturas, llamadas, monkeypatch):
    def buscar_id(external_id, source, **_):
        llamadas.append(("find", source, external_id))
        return {"movie_results": [{"id": 872585}], "tv_results": []}

    monkeypatch.setattr(tmdb, "find", buscar_id)
    _crear(raiz, "Oppenheimer (2023) {tmdb-404} {imdb-tt15398776}/Oppenheimer.2023.mkv")
    library.sync_instance(conn, _instancia(conn, raiz))
    assert _pasada(conn)["identificadas"] == 1
    assert next(iter(_filas(conn).values()))["tmdb_id"] == "872585"


def test_tmdb_caido_tras_avanzar_espera_su_intervalo(conn, raiz, lecturas, llamadas, monkeypatch):
    monkeypatch.setattr(carpeta, "BUSQUEDAS_POR_ESCANEO", 0)
    monkeypatch.setattr(carpeta, "PAUSA_ENTRE_TITULOS", 0)
    _crear(raiz, "Uno (2001).mkv", "Dos (2002).mkv", "Tres (2003).mkv")
    library.sync_instance(conn, _instancia(conn, raiz))
    real = tmdb.search
    veces = []

    def a_veces(*a, **k):
        veces.append(1)
        if len(veces) == 2:
            raise IntegrationError("Tiempo agotado")
        return real(*a, **k)

    monkeypatch.setattr(tmdb, "search", a_veces)
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)
    assert r["status"] == "completed" and r["next_run_at"] > scheduler._now_iso()


def test_lo_pedido_mientras_corria_no_se_pierde(conn, raiz, lecturas, llamadas, monkeypatch):
    monkeypatch.setattr(carpeta, "BUSQUEDAS_POR_ESCANEO", 0)
    _crear(raiz, "Uno (2001).mkv")
    library.sync_instance(conn, _instancia(conn, raiz))
    real = carpeta.identificar_pendientes

    def con_escaneo_en_medio(c, **kw):
        r = real(c, **kw)
        scheduler.pedir_pronto(c, scheduler.TASK_CARPETAS)   # a scan with new titles, while the pass ran
        return {**r, "quedan": 0}

    monkeypatch.setattr(carpeta, "identificar_pendientes", con_escaneo_en_medio)
    conn.execute("UPDATE scheduled_tasks SET next_run_at = '2999-01-01T00:00:00+00:00' WHERE task_key = ?",
                 (scheduler.TASK_CARPETAS,))
    conn.commit()
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)
    assert r["next_run_at"] <= scheduler._now_iso()
