"""Calcular una tanda de temporadas (Detective Conan: 31 temporadas, más de mil ficheros) sin repetir trabajo.

Se cuentan subprocesos, conexiones y llamadas, no segundos: lo que tarda cada una depende del disco y de la red.
"""
from __future__ import annotations

import sqlite3
import threading

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import media_probe
from emuwarez_uploadrr.services.season_pack import build_season_pack_plan
from tests.test_season_pack import _seed_episode, _seed_series_season

pytestmark = pytest.mark.usefixtures("ficheros_de_mentira")


def _abrir(isolated_db):
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _sembrar_tanda(conn, tmp_path, temporadas: int, capitulos: int, *, source="BluRay") -> list[int]:
    """Una serie con `temporadas` temporadas completas de `capitulos` capítulos, cada una en su carpeta."""
    serie, primera = _seed_series_season(conn, series_title="Detective Conan", year=1996)
    conn.execute("UPDATE library_items SET tmdb_id = '30983' WHERE id = ?", (serie,))
    ids = [primera]
    for n in range(2, temporadas + 1):
        ids.append(conn.execute(
            "INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status, "
            "parent_id, season_number, updated_at) VALUES ('season', ?, 1996, 'Disponible', 'Sin petición', 'N/A', "
            "?, ?, CURRENT_TIMESTAMP)", (f"Detective Conan - Temporada {n}", serie, n)).lastrowid)
    for n, temporada in enumerate(ids, start=1):
        carpeta = tmp_path / "Detective Conan" / f"Season {n:02d}"
        carpeta.mkdir(parents=True)
        for c in range(1, capitulos + 1):
            fichero = carpeta / f"Detective Conan - S{n:02d}E{c:02d}.mkv"
            fichero.write_bytes(b"video")
            _seed_episode(conn, temporada, number=c, title=f"Detective Conan S{n:02d}E{c:02d}", path=str(fichero),
                          quality="Bluray-1080p", video_codec="x264", audio_codec="AC3", audio_languages="spa",
                          source=source)
        conn.execute("UPDATE library_items SET season_number = ? WHERE parent_id = ?", (n, temporada))
    conn.commit()
    return ids


@pytest.fixture
def conexiones(monkeypatch):
    """Las conexiones SQLite que se abren desde que se pide la fixture."""
    abiertas = []
    real = sqlite3.connect

    def _connect(*a, **k):
        abiertas.append(a)
        return real(*a, **k)
    monkeypatch.setattr(sqlite3, "connect", _connect)
    return abiertas


@pytest.fixture
def lecturas(monkeypatch):
    """Las veces que se lanza `mediainfo` (el de mentira de `ficheros_de_mentira`)."""
    leidos = []
    real = media_probe.run_mediainfo_json

    def _lee(path):
        leidos.append(str(path))
        return real(path)
    monkeypatch.setattr(media_probe, "run_mediainfo_json", _lee)
    return leidos


def test_el_plan_de_un_pack_no_abre_conexiones_propias(isolated_db, tmp_path, conexiones):
    """Cada capítulo abría unas doce (los mappings de rutas y el ajuste de la herramienta de Source, una por lectura):
    más de diez mil en una tanda de 31 temporadas."""
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 12)
    del conexiones[:]
    plan = build_season_pack_plan(temporada, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert len(plan["episodes"]) == 12
    assert conexiones == []
    conn.close()


# --- Las plataformas de TMDb se piden una vez por serie ---

@pytest.fixture
def tmdb_simulado(monkeypatch):
    """TMDb con clave y sin red: contesta que la serie está en Netflix y apunta cada petición de plataformas."""
    from emuwarez_uploadrr.integrations import tmdb
    pedidas = []

    def _request_json(metodo, url, **k):
        if "watch/providers" in url:
            pedidas.append(url.split("?")[0])
            return {"results": {"ES": {"flatrate": [{"provider_name": "Netflix"}]}}}
        return {"name": "Detective Conan"}
    monkeypatch.setattr(tmdb, "request_json", _request_json)
    monkeypatch.setattr(tmdb, "_get_tmdb_api_key", lambda conn=None: "clave")
    return pedidas


def test_una_tanda_pregunta_a_tmdb_por_las_plataformas_una_sola_vez(isolated_db, tmp_path, tmdb_simulado):
    """Con source WEB-DL y sin proveedor en el nombre, cada temporada preguntaba dos veces por la misma serie."""
    conn = _abrir(isolated_db)
    temporadas = _sembrar_tanda(conn, tmp_path, 3, 2, source="WEB-DL")
    for temporada in temporadas:
        plan = build_season_pack_plan(temporada, conn=conn)
        assert plan["provider"] == "NF" and plan["provider_source"] == "tmdb", plan
    assert tmdb_simulado == ["https://api.themoviedb.org/3/tv/30983/watch/providers"]
    conn.close()


def test_las_plataformas_guardadas_caducan(tmdb_simulado, monkeypatch):
    from emuwarez_uploadrr.services import source_assistant as sa
    reloj = [1000.0]
    monkeypatch.setattr(sa.time, "monotonic", lambda: reloj[0])

    assert sa.get_tmdb_available_providers(7, "season") == ["NF"]
    # Un capítulo de la misma serie no vuelve a preguntar; la película con ese id u otra región, sí.
    assert sa.get_tmdb_available_providers(7, "episode") == ["NF"]
    assert len(tmdb_simulado) == 1
    sa.get_tmdb_available_providers(7, "movie")
    sa.get_tmdb_available_providers(7, "season", region="US")
    assert len(tmdb_simulado) == 3
    reloj[0] += sa._PROVEEDORES_TMDB_SEGUNDOS + 1
    assert sa.get_tmdb_available_providers(7, "episode") == ["NF"]
    assert len(tmdb_simulado) == 4


def test_lo_que_devuelve_la_cache_de_plataformas_no_se_puede_estropear(tmdb_simulado):
    from emuwarez_uploadrr.services import source_assistant as sa
    sa.get_tmdb_available_providers(8, "tv").append("AMZN")
    sa.get_tmdb_available_providers(8, "tv").append("AMZN")
    assert sa.get_tmdb_available_providers(8, "tv") == ["NF"]
    assert len(tmdb_simulado) == 1


def test_un_fallo_de_tmdb_o_no_tener_clave_no_se_guarda_como_sin_plataformas(tmdb_simulado, monkeypatch):
    from emuwarez_uploadrr.integrations import tmdb
    from emuwarez_uploadrr.services import transient_failures
    from emuwarez_uploadrr.services import source_assistant as sa
    real = tmdb.request_json
    antes = transient_failures.cuenta()

    def _caido(metodo, url, **k):
        raise OSError("sin red")
    monkeypatch.setattr(tmdb, "request_json", _caido)
    assert sa.get_tmdb_available_providers(9, "tv") == []
    assert transient_failures.cuenta() == antes + 1
    monkeypatch.setattr(tmdb, "request_json", real)
    assert sa.get_tmdb_available_providers(9, "tv") == ["NF"]

    # Sin clave no se pregunta ni cuenta como fallo, y al ponerla se pregunta.
    monkeypatch.setattr(tmdb, "_get_tmdb_api_key", lambda conn=None: None)
    assert sa.get_tmdb_available_providers(10, "tv") == []
    assert transient_failures.cuenta() == antes + 1 and len(tmdb_simulado) == 1
    monkeypatch.setattr(tmdb, "_get_tmdb_api_key", lambda conn=None: "clave")
    assert sa.get_tmdb_available_providers(10, "tv") == ["NF"]


# --- El plan de una temporada se calcula una vez ---

@pytest.fixture
def calculos(monkeypatch):
    """Los planes que se calculan de verdad (los que no salen de los ya calculados): [(temporada, ajustes)]."""
    from emuwarez_uploadrr.services import season_pack as sp
    hechos = []
    real = sp._calcular_plan

    def _calcula(season_id, conn, turno, **ajustes):
        hechos.append((season_id, {k: v for k, v in ajustes.items() if v}))
        return real(season_id, conn, turno, **ajustes)
    monkeypatch.setattr(sp, "_calcular_plan", _calcula)
    return hechos


def test_la_comprobacion_tras_la_vista_previa_no_recalcula_el_plan(isolated_db, tmp_path, calculos, lecturas):
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 4)
    plan = build_season_pack_plan(temporada, conn=conn)
    leidos = len(lecturas)
    comprobado = run_upload_checks(conn, temporada, scope="content")
    assert comprobado["nombre"] == plan["season_pack_title"]
    assert len(calculos) == 1 and len(lecturas) == leidos
    # Y lo que pide la cola con los mismos ajustes, tampoco.
    from emuwarez_uploadrr.services.upload_queue import _ajustes_de_pack
    assert build_season_pack_plan(temporada, conn=conn, **_ajustes_de_pack(None)) == plan
    assert len(calculos) == 1
    conn.close()


def test_otros_ajustes_u_otro_tracker_son_otro_plan(isolated_db, tmp_path, calculos):
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    normal = build_season_pack_plan(temporada, conn=conn)
    # Un Source vacío es no elegir ninguno: el mismo plan.
    assert build_season_pack_plan(temporada, conn=conn, source_override="") == normal
    assert len(calculos) == 1
    de_nobs = build_season_pack_plan(temporada, conn=conn, tracker="nobs")
    con_source = build_season_pack_plan(temporada, conn=conn, source_override="WEB-DL")
    assert "WEB-DL" in con_source["season_pack_title"] and "WEB-DL" not in normal["season_pack_title"]
    assert len(calculos) == 3
    # Cada uno sigue guardado: volver a pedirlos no calcula nada.
    assert build_season_pack_plan(temporada, conn=conn, tracker="nobs") == de_nobs
    assert build_season_pack_plan(temporada, conn=conn, source_override="WEB-DL") == con_source
    assert build_season_pack_plan(temporada, conn=conn) == normal
    assert len(calculos) == 3
    conn.close()


def test_un_plan_con_otro_titulo_guarda_propuestas_y_el_anterior_deja_de_valer(isolated_db, tmp_path, calculos):
    """El Título elegido se guarda en la propuesta de cada capítulo, y de ella sale el plan sin ajustes: el que estaba
    guardado ya no es el que se calcularía."""
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    normal = build_season_pack_plan(temporada, conn=conn)
    con_titulo = build_season_pack_plan(temporada, conn=conn, title_override="Case Closed")
    assert con_titulo["season_pack_title"].startswith("Case Closed")
    assert build_season_pack_plan(temporada, conn=conn, title_override="Case Closed") == con_titulo
    assert len(calculos) == 2
    despues = build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 3
    assert despues["season_pack_title"] == normal["season_pack_title"]
    assert [e["nombre"] for e in despues["episodes"]] == [e["nombre"] for e in con_titulo["episodes"]]
    conn.close()


def test_un_fichero_que_cambia_recalcula_el_plan(isolated_db, tmp_path, calculos):
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 3)
    build_season_pack_plan(temporada, conn=conn)
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 1
    fichero = next((tmp_path / "Detective Conan" / "Season 01").iterdir())
    fichero.write_bytes(b"otro video, mas largo")
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 2
    conn.close()


def test_un_ajuste_guardado_o_un_capitulo_que_cambia_recalculan_el_plan(isolated_db, tmp_path, calculos):
    from emuwarez_uploadrr.services.settings import set_setting
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    build_season_pack_plan(temporada, conn=conn)
    set_setting(conn, "source_engine.enabled", "false")
    conn.commit()
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 2
    # Lo que la sincronización toca en cada pasada sin cambiar nada no cuenta…
    conn.execute("UPDATE library_items SET last_seen_at = 'ahora', updated_at = 'ahora' WHERE parent_id = ?",
                 (temporada,))
    conn.commit()
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 2
    # …y lo que cambia el nombre, sí.
    conn.execute("UPDATE library_items SET release_group = 'GRP' WHERE parent_id = ?", (temporada,))
    conn.commit()
    plan = build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 3 and plan["release_tag"] == "GRP"
    conn.close()


def test_una_propuesta_editada_a_mano_recalcula_el_plan(isolated_db, tmp_path, calculos):
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    build_season_pack_plan(temporada, conn=conn)
    conn.execute("UPDATE nomenclature_proposals SET fields_json = '{}' WHERE id = (SELECT MAX(id) FROM "
                 "nomenclature_proposals)")
    conn.commit()
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 2
    conn.close()


def test_sincronizar_la_biblioteca_olvida_los_planes(isolated_db, tmp_path, calculos):
    from emuwarez_uploadrr.services.library import sync
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    build_season_pack_plan(temporada, conn=conn)
    with sync._lib_sync_guard():
        pass
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 2
    conn.close()


def test_un_plan_guardado_caduca(isolated_db, tmp_path, calculos, monkeypatch):
    from emuwarez_uploadrr.services import season_pack as sp
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    reloj = [50.0]
    monkeypatch.setattr(sp.time, "monotonic", lambda: reloj[0])
    build_season_pack_plan(temporada, conn=conn)
    reloj[0] += sp._PLANES_SEGUNDOS - 1
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 1
    reloj[0] += 2
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 2
    conn.close()


def test_tocar_el_plan_recibido_no_estropea_el_guardado(isolated_db, tmp_path, calculos):
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    primero = build_season_pack_plan(temporada, conn=conn)
    primero["episodes"].clear()
    primero["warnings"].append("tocado")
    segundo = build_season_pack_plan(temporada, conn=conn)
    assert len(segundo["episodes"]) == 2 and "tocado" not in segundo["warnings"]
    segundo["episodes"][0]["nombre"] = "otro"
    assert build_season_pack_plan(temporada, conn=conn)["episodes"][0]["nombre"] != "otro"
    assert len(calculos) == 1
    conn.close()


def test_un_plan_bloqueado_tambien_se_guarda_y_uno_cancelado_no(isolated_db, tmp_path, calculos, monkeypatch):
    from emuwarez_uploadrr.services import season_pack as sp
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 3)
    conn.execute("UPDATE library_items SET local_status = 'Faltante' WHERE parent_id = ? AND episode_number = 2",
                 (temporada,))
    conn.commit()
    assert build_season_pack_plan(temporada, conn=conn)["status"] == "blocked"
    assert build_season_pack_plan(temporada, conn=conn)["status"] == "blocked"
    assert len(calculos) == 1

    conn.execute("UPDATE library_items SET local_status = 'Disponible' WHERE parent_id = ?", (temporada,))
    conn.commit()
    real = sp.build_nomenclature_proposal

    def _cancela(item_id, **k):
        sp.request_season_plan_cancel(temporada)
        return real(item_id, **k)
    monkeypatch.setattr(sp, "build_nomenclature_proposal", _cancela)
    assert build_season_pack_plan(temporada, conn=conn)["status"] == "cancelled"
    monkeypatch.setattr(sp, "build_nomenclature_proposal", real)
    assert build_season_pack_plan(temporada, conn=conn)["status"] == "valid"
    assert len(calculos) == 3
    conn.close()


def test_un_plan_calculado_con_tmdb_caido_no_se_guarda(isolated_db, tmp_path, calculos, tmdb_simulado, monkeypatch):
    """Sin esto, el plan sin proveedor de un mal momento de TMDb se serviría hasta caducar, por mucho que se
    reabriera el asistente."""
    from emuwarez_uploadrr.integrations import tmdb
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2, source="WEB-DL")
    real = tmdb.request_json

    def _caido(metodo, url, **k):
        raise OSError("sin red")
    monkeypatch.setattr(tmdb, "request_json", _caido)
    assert build_season_pack_plan(temporada, conn=conn)["provider"] is None
    monkeypatch.setattr(tmdb, "request_json", real)
    assert build_season_pack_plan(temporada, conn=conn)["provider"] == "NF"
    assert build_season_pack_plan(temporada, conn=conn)["provider"] == "NF"
    assert len(calculos) == 2
    conn.close()


def test_un_plan_calculado_con_mediainfo_fallando_no_se_guarda(isolated_db, tmp_path, calculos, monkeypatch):
    """Un `mediainfo` que agota su tiempo en un capítulo deja el plan sin lo que ese fichero diría (una pista sin
    idioma, por ejemplo): al recuperarse hay que volver a calcularlo, no servir el incompleto."""
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 3)
    real = media_probe.run_mediainfo_json
    fallan = [True]

    def _lee(path):
        if fallan[0] and str(path).endswith("E02.mkv"):
            raise TimeoutError("mediainfo no respondió")
        return real(path)
    monkeypatch.setattr(media_probe, "run_mediainfo_json", _lee)
    build_season_pack_plan(temporada, conn=conn)
    fallan[0] = False
    build_season_pack_plan(temporada, conn=conn)
    build_season_pack_plan(temporada, conn=conn)
    assert len(calculos) == 2
    conn.close()


def test_marcar_la_instancia_como_de_anime_recalcula_el_plan(isolated_db, tmp_path, calculos):
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    instancia = conn.execute(
        "INSERT INTO instances (name, type, url, api_key) VALUES ('Sonarr', 'sonarr', 'http://sonarr', 'k')").lastrowid
    conn.execute("UPDATE library_items SET instance_id = ?", (instancia,))
    conn.commit()
    build_season_pack_plan(temporada, conn=conn, tracker="nobs")
    conn.execute("UPDATE instances SET is_anime = 1 WHERE id = ?", (instancia,))
    conn.commit()
    build_season_pack_plan(temporada, conn=conn, tracker="nobs")
    assert len(calculos) == 2
    conn.close()


class _PlanLento:
    """Deja el primer plan parado dentro de su primer capítulo hasta que se le suelta, y apunta cuántos hay a la vez."""

    def __init__(self, monkeypatch):
        from emuwarez_uploadrr.services import season_pack as sp
        self.dentro = threading.Event()
        self.soltar = threading.Event()
        self.a_la_vez = self.maximo = 0
        self._cerrojo = threading.Lock()
        real_plan, real_propuesta = sp._calcular_plan, sp.build_nomenclature_proposal

        def _calcula(*a, **k):
            with self._cerrojo:
                self.a_la_vez += 1
                self.maximo = max(self.maximo, self.a_la_vez)
            try:
                return real_plan(*a, **k)
            finally:
                with self._cerrojo:
                    self.a_la_vez -= 1

        def _propuesta(item_id, **k):
            self.dentro.set()
            assert self.soltar.wait(10)
            return real_propuesta(item_id, **k)
        monkeypatch.setattr(sp, "_calcular_plan", _calcula)
        monkeypatch.setattr(sp, "build_nomenclature_proposal", _propuesta)


def _en_otro_hilo(isolated_db, temporada, **ajustes):
    """Pide el plan en otro hilo, con su propia conexión, como cada petición del API. Devuelve (hilo, resultado)."""
    resultado = []

    def _pide():
        conn = connect(isolated_db / "emuwarez_uploadrr.db")
        try:
            resultado.append(build_season_pack_plan(temporada, conn=conn, **ajustes))
        finally:
            conn.close()
    hilo = threading.Thread(target=_pide, daemon=True)
    hilo.start()
    return hilo, resultado


def test_dos_peticiones_simultaneas_del_mismo_plan_lo_calculan_una_vez(isolated_db, tmp_path, calculos, monkeypatch):
    """Una comprobación abandonada y la nueva de la misma temporada: la segunda espera a la primera y recibe su plan,
    en vez de calcularlo a la vez y escribir las dos el mismo avance."""
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 3)
    conn.close()
    lento = _PlanLento(monkeypatch)
    primero, plan1 = _en_otro_hilo(isolated_db, temporada)
    assert lento.dentro.wait(10)
    segundo, plan2 = _en_otro_hilo(isolated_db, temporada)
    segundo.join(0.3)
    assert segundo.is_alive() and len(calculos) == 1      # esperando, no calculando
    lento.soltar.set()
    primero.join(10)
    segundo.join(10)
    assert plan1 and plan1 == plan2 and plan1[0]["status"] == "valid"
    assert len(calculos) == 1 and lento.maximo == 1


def test_dos_planes_distintos_de_una_temporada_no_se_solapan(isolated_db, tmp_path, calculos, monkeypatch):
    """Con otros ajustes es otro plan, pero el avance es por temporada: van uno detrás de otro."""
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 3)
    conn.close()
    lento = _PlanLento(monkeypatch)
    primero, plan1 = _en_otro_hilo(isolated_db, temporada)
    assert lento.dentro.wait(10)
    segundo, plan2 = _en_otro_hilo(isolated_db, temporada, title_override="Case Closed")
    segundo.join(0.3)
    assert segundo.is_alive() and len(calculos) == 1
    lento.soltar.set()
    primero.join(10)
    segundo.join(10)
    assert plan1[0]["status"] == plan2[0]["status"] == "valid"
    assert len(calculos) == 2 and lento.maximo == 1


def test_los_planes_de_temporadas_distintas_no_se_esperan(isolated_db, tmp_path, monkeypatch):
    conn = _abrir(isolated_db)
    una, otra = _sembrar_tanda(conn, tmp_path, 2, 2)
    conn.close()
    lento = _PlanLento(monkeypatch)
    primero, _ = _en_otro_hilo(isolated_db, una)
    assert lento.dentro.wait(10)
    segundo, _ = _en_otro_hilo(isolated_db, otra)
    for _ in range(100):
        if lento.maximo == 2:
            break
        segundo.join(0.05)
    assert lento.maximo == 2
    lento.soltar.set()
    primero.join(10)
    segundo.join(10)


def test_cancelar_alcanza_al_plan_que_espera_y_no_al_siguiente(isolated_db, tmp_path, calculos, monkeypatch):
    """La bandera de cancelación era por temporada y se bajaba al empezar cada plan: cancelar el abandonado podía
    cancelar el nuevo, o perderse."""
    from emuwarez_uploadrr.services import season_pack as sp
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 3)
    lento = _PlanLento(monkeypatch)
    primero, plan1 = _en_otro_hilo(isolated_db, temporada)
    assert lento.dentro.wait(10)
    segundo, plan2 = _en_otro_hilo(isolated_db, temporada)
    segundo.join(0.3)
    sp.request_season_plan_cancel(temporada)
    lento.soltar.set()
    primero.join(10)
    segundo.join(10)
    assert plan1[0]["status"] == plan2[0]["status"] == "cancelled"
    assert len(calculos) == 1
    # El que se pide después de cancelar es otro: se calcula entero.
    assert build_season_pack_plan(temporada, conn=conn)["status"] == "valid"
    assert sp.get_season_plan_progress(temporada)["done"] == 3
    conn.close()


def test_cerrar_el_asistente_no_cancela_el_plan_de_un_trabajo_de_la_cola(isolated_db, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import season_pack as sp
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 3)
    conn.close()
    lento = _PlanLento(monkeypatch)
    de_la_cola, plan = _en_otro_hilo(isolated_db, temporada, cancelable=False)
    assert lento.dentro.wait(10)
    sp.request_season_plan_cancel(temporada)
    lento.soltar.set()
    de_la_cola.join(10)
    assert plan[0]["status"] == "valid"


def test_con_una_escritura_a_medias_no_se_espera_al_plan_en_curso(isolated_db, tmp_path, calculos, monkeypatch):
    """Quien calcula guarda propuestas: esperarle con la base cogida sería esperarse el uno al otro."""
    conn = _abrir(isolated_db)
    temporada, = _sembrar_tanda(conn, tmp_path, 1, 2)
    lento = _PlanLento(monkeypatch)
    primero, _ = _en_otro_hilo(isolated_db, temporada)
    assert lento.dentro.wait(10)
    lento.soltar.set()          # el de este hilo no se queda parado en su primer capítulo
    conn.execute("UPDATE library_items SET title = title WHERE id = ?", (temporada,))
    assert conn.in_transaction
    assert build_season_pack_plan(temporada, conn=conn)["status"] == "valid"
    conn.commit()
    primero.join(10)
    assert len(calculos) == 2
    conn.close()


# --- La tanda entera ---

def test_una_tanda_de_31_temporadas_no_repite_trabajo(isolated_db, tmp_path, calculos, lecturas, conexiones,
                                                       tmdb_simulado):
    """Lo que hace el asistente con Detective Conan: la comprobación de contenido de cada temporada (de ella sale su
    nombre), otra pasada de comprobaciones y, al subir, el plan que pide la cola dos veces por temporada. Antes eran
    cuatro planes por temporada, con todos los ficheros leídos otra vez en cada pasada (no cabían en la caché de
    MediaInfo), unas doce conexiones SQLite por capítulo y dos consultas a TMDb por temporada."""
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    from emuwarez_uploadrr.services.upload_queue import _ajustes_de_pack
    temporadas_n, capitulos_n = 31, 12
    conn = _abrir(isolated_db)
    temporadas = _sembrar_tanda(conn, tmp_path, temporadas_n, capitulos_n, source="WEB-DL")
    ajustes = {"title": "Detective Conan"}
    del conexiones[:]

    nombres = [run_upload_checks(conn, t, scope="content", ajustes=ajustes)["nombre"] for t in temporadas]
    assert len(set(nombres)) == temporadas_n and all("NF WEB-DL" in n for n in nombres), nombres[:2]
    assert len(calculos) == temporadas_n
    # Cada fichero, una vez; el primero de cada temporada, otra con el source de Sonarr (la comparación de Source).
    assert len(lecturas) <= temporadas_n * (capitulos_n + 1)
    assert len(tmdb_simulado) == 1
    leidos = len(lecturas)

    assert [run_upload_checks(conn, t, scope="content", ajustes=ajustes)["nombre"] for t in temporadas] == nombres
    for t in temporadas:
        for _ in range(2):
            plan = build_season_pack_plan(t, conn=conn, **_ajustes_de_pack(ajustes))
            assert plan["status"] == "valid", plan["errors"]
    assert len(calculos) == temporadas_n
    assert len(lecturas) == leidos
    assert len(tmdb_simulado) == 1
    assert conexiones == []
    conn.close()
