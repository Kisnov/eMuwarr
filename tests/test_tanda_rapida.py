"""Calcular una tanda de temporadas (Detective Conan: 31 temporadas, más de mil ficheros) sin repetir trabajo.

Se cuentan subprocesos, conexiones y llamadas, no segundos: lo que tarda cada una depende del disco y de la red.
"""
from __future__ import annotations

import sqlite3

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


def test_las_plataformas_guardadas_caducan(monkeypatch):
    from emuwarez_uploadrr.services import source_assistant as sa
    respuestas = [["NF"], ["NF", "AMZN"], [], ["DSNP"]]
    pedidas = []

    def _crudo(tmdb_id, media_type, region="ES"):
        pedidas.append((tmdb_id, media_type, region))
        return respuestas[len(pedidas) - 1]
    reloj = [1000.0]
    monkeypatch.setattr(sa, "_get_tmdb_available_providers_raw", _crudo)
    monkeypatch.setattr(sa.time, "monotonic", lambda: reloj[0])

    assert sa.get_tmdb_available_providers(7, "season") == ["NF"]
    # Un capítulo de la misma serie no vuelve a preguntar; otra región u otro tipo, sí.
    assert sa.get_tmdb_available_providers(7, "episode") == ["NF"]
    assert len(pedidas) == 1
    reloj[0] += sa._PROVEEDORES_TMDB_SEGUNDOS + 1
    assert sa.get_tmdb_available_providers(7, "episode") == ["NF", "AMZN"]
    # Sin plataformas (o sin respuesta de TMDb) se vuelve a preguntar mucho antes.
    assert sa.get_tmdb_available_providers(7, "movie") == []
    reloj[0] += sa._PROVEEDORES_TMDB_VACIO_SEGUNDOS + 1
    assert sa.get_tmdb_available_providers(7, "movie") == ["DSNP"]
    assert [p[1] for p in pedidas] == ["season", "episode", "movie", "movie"]


def test_lo_que_devuelve_la_cache_de_plataformas_no_se_puede_estropear(monkeypatch):
    from emuwarez_uploadrr.services import source_assistant as sa
    monkeypatch.setattr(sa, "_get_tmdb_available_providers_raw", lambda *a, **k: ["NF"])
    sa.get_tmdb_available_providers(8, "tv").append("AMZN")
    sa.get_tmdb_available_providers(8, "tv").append("AMZN")
    assert sa.get_tmdb_available_providers(8, "tv") == ["NF"]
