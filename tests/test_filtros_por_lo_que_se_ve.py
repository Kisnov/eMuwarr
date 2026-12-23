"""Proveedor, Resolución, Source, Grupo, eMuwarez y Aportes miran la biblioteca
entera.

Se filtraban en el navegador sobre lo que había cargado, y con un filtro puesto
eso eran las primeras LOAD_LIMIT (20.000) filas en plano. La biblioteca de
verdad tiene unas 52.400, así que un valor que el desplegable ofrecía podía no
devolver nada. Ahora filtra el servidor, sobre lo que enseña cada columna (en
una serie o temporada, lo que comparten sus capítulos).
"""
from __future__ import annotations

import random

import pytest

from emuwarez_uploadrr.services.library import count_library, list_library, list_library_agrupada

LIMITE = 20000  # el tope del endpoint, y LOAD_LIMIT en LibraryPage


@pytest.fixture
def biblioteca_grande(client, auth_headers):
    """Más películas de relleno que el tope, y detrás lo que se busca: en plano
    las temporadas y capítulos van después de todo lo de arriba, y por título
    las Z al final."""
    from emuwarez_uploadrr.database import connect, db_path, init_db

    conn = connect(db_path()); init_db(conn)
    conn.executemany(
        "INSERT INTO library_items (item_type, title, local_status, resolution) "
        "VALUES ('movie', ?, 'Disponible', '1080p')",
        [(f"a{n:05d}",) for n in range(LIMITE + 1)])
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, resolution, source, path)
           VALUES ('movie', 'Zulu', 'Disponible', '2160p', 'WEB-DL',
                   '/data/Zulu.2020.2160p.AMZN.WEB-DL.DDP5.1.H.265-GRP.mkv')""")

    def serie(titulo, resoluciones):
        sid = conn.execute(
            "INSERT INTO library_items (item_type, title, local_status) VALUES ('series', ?, 'Disponible')",
            (titulo,)).lastrowid
        temporadas = {}
        for t, res in enumerate(resoluciones, start=1):
            tid = conn.execute(
                """INSERT INTO library_items (item_type, title, local_status, parent_id, season_number)
                   VALUES ('season', ?, 'Disponible', ?, ?)""", (f"{titulo} T{t}", sid, t)).lastrowid
            temporadas[t] = tid
            for e in (1, 2):
                conn.execute(
                    """INSERT INTO library_items (item_type, title, local_status, parent_id,
                                                  season_number, episode_number, resolution,
                                                  source, release_group)
                       VALUES ('episode', ?, 'Disponible', ?, ?, ?, ?, 'BluRay', 'GRP')""",
                    (f"{titulo} S{t:02d}E{e:02d}", tid, t, e, res))
        return sid, temporadas

    uniforme, _ = serie("Zyx", ["2160p", "2160p"])
    mezclada, temporadas = serie("Zzz", ["2160p", "1080p"])
    conn.commit(); conn.close()
    return client, auth_headers, {"uniforme": uniforme, "mezclada": mezclada, "t1": temporadas[1]}


def _pedir(cliente, cab, **filtros):
    r = cliente.get("/api/library", params={"limit": LIMITE, **filtros}, headers=cab)
    assert r.status_code == 200, r.text
    return r.json()


def test_lo_que_cumple_queda_mas_alla_del_tope(biblioteca_grande):
    """El punto de partida: lo que se busca no estaba en lo que se cargaba."""
    cliente, cab, _ = biblioteca_grande
    titulos = {i["title"] for i in _pedir(cliente, cab)["items"]}
    assert "Zulu" not in titulos and "Zzz T1" not in titulos


def test_resolucion_mira_la_biblioteca_entera_y_sube_al_nivel_mas_alto(biblioteca_grande):
    cliente, cab, ids = biblioteca_grande
    datos = _pedir(cliente, cab, resolution="2160p")
    # Zyx cumple entera y de Zzz solo T1: las dos salen como serie.
    assert {i["title"] for i in datos["items"]} == {"Zulu", "Zyx", "Zzz"}
    assert datos["total"] == 3
    assert ids["mezclada"] in {i["id"] for i in datos["items"]}


def test_proveedor_source_y_grupo_tambien(biblioteca_grande):
    cliente, cab, _ = biblioteca_grande
    proveedores = cliente.get("/api/library/filter-options", headers=cab).json()["providers"]
    assert proveedores == ["Amazon (AMZN)"]
    assert [i["title"] for i in _pedir(cliente, cab, provider="Amazon (AMZN)")["items"]] == ["Zulu"]
    assert {i["title"] for i in _pedir(cliente, cab, source="BluRay")["items"]} == {"Zyx", "Zzz"}
    assert {i["title"] for i in _pedir(cliente, cab, release_group="GRP")["items"]} == {"Zyx", "Zzz"}
    # Entre columnas se cruzan.
    assert {i["title"] for i in _pedir(cliente, cab, source="BluRay", resolution="2160p")["items"]} == {"Zyx", "Zzz"}


def test_el_tope_y_el_desplazamiento_van_despues_de_filtrar(biblioteca_grande):
    cliente, cab, _ = biblioteca_grande
    r = cliente.get("/api/library?resolution=2160p&limit=1&offset=1", headers=cab).json()
    assert r["total"] == 3 and [i["title"] for i in r["items"]] == ["Zyx"]


def test_solo_se_montan_las_filas_de_la_pagina(biblioteca_grande, monkeypatch):
    """Con un filtro de columna se leía la biblioteca entera (y los capítulos de todas las series) para filtrarla en
    Python: 1-3 s con 20.000 filas."""
    from emuwarez_uploadrr.web.api import library as api
    cliente, cab, ids = biblioteca_grande
    montadas, resumidas = [], []
    montar, resumir = api._to_lib_response, api._batch_rollups
    monkeypatch.setattr(api, "_to_lib_response", lambda r, *a, **k: (montadas.append(r["id"]), montar(r, *a, **k))[1])
    monkeypatch.setattr(api, "_batch_rollups", lambda conn, series, temporadas, sp: (
        resumidas.extend([*series, *temporadas]), resumir(conn, series, temporadas, sp))[1])
    datos = cliente.get("/api/library?release_group=GRP&limit=1", headers=cab).json()
    assert datos["total"] == 2 and [i["id"] for i in datos["items"]] == montadas == resumidas == [ids["uniforme"]]


# --- El SQL del filtro contra lo que pinta la lista ------------------------------------------------

AMAZON, NETFLIX = "Amazon (AMZN)", "Netflix (NF)"


@pytest.fixture
def biblioteca(isolated_db):
    """Al azar (siempre la misma): series uniformes y mezcladas, especiales, valores vacíos, mayúsculas y acentos."""
    from emuwarez_uploadrr.database import connect, db_path, init_db

    azar = random.Random(7)
    conn = connect(db_path()); init_db(conn)

    def valores() -> dict:
        return {"resolution": azar.choice(["2160p", "1080p", None, ""]), "source": azar.choice(["WEB-DL", "BluRay", None]),
                "release_group": azar.choice(["GRUPO", "grupo", "Ñandú", "ñandú", "", None]),
                "proveedor": azar.choice(["AMZN", "NF", "nf", "", "HBOMAX"])}

    def poner(tipo, padre=None, temporada=None, estado="Disponible", *, v=None, **columnas) -> int:
        v = dict(v or {})
        proveedor = v.pop("proveedor", None)
        emu = azar.choice([0, 1, 1, 2, None])
        fila = {"item_type": tipo, "title": f"{tipo} {azar.random()}", "parent_id": padre, "season_number": temporada,
                "local_status": estado, "emu_in_catalog": emu,
                "emu_aportes": azar.choice([None, "", "[]", "roto", '[{"tipo": "x"}]']) if emu == 1 else None, **v, **columnas}
        if proveedor is not None and estado != "Faltante":
            fila["path"] = f"/data/{azar.choice(['media', 'NF'])}/T.1080p.{proveedor}.{v['source'] or 'x'}.H.264-G.mkv"
        return conn.execute(f"INSERT INTO library_items ({', '.join(fila)}) VALUES ({', '.join('?' * len(fila))})",
                            list(fila.values())).lastrowid

    estados = ["Disponible"] * 5 + ["Faltante", "Subido", "Descargando"]
    for _ in range(60):
        poner("movie", estado=azar.choice(estados), v=valores())
    for _ in range(40):
        serie, uniforme, v = poner("series"), azar.random() < 0.6, valores()
        for temporada in range(azar.choice([0, 1]), azar.randrange(1, 4)):
            # Algunas temporadas traen su propio valor, que gana al de sus capítulos.
            propio = {"resolution": "2160p", "release_group": "", "path": "/d/T.NF.WEB-DL"} if azar.random() < 0.1 else {}
            tid = poner("season", serie, temporada, **propio)
            v = v if uniforme and temporada else valores()
            for _e in range(azar.randrange(4)):
                poner("episode", tid, temporada, azar.choice(estados),
                      v=v if azar.random() < 0.9 else {**v, azar.choice(["release_group", "resolution"]): None})
    conn.commit()
    yield conn
    conn.close()


def _lo_que_enseña(conn, ignore_specials: bool) -> list[dict]:
    """Todas las filas como las pinta la lista."""
    from emuwarez_uploadrr.web.api.library import _batch_rollups, _to_lib_response
    filas = list_library(conn, limit=-1, ignore_specials=ignore_specials)
    ids = {tipo: [f["id"] for f in filas if f["item_type"] == tipo] for tipo in ("series", "season")}
    resumenes = _batch_rollups(conn, ids["series"], ids["season"], ignore_specials)
    return [_to_lib_response(f, conn, resumenes).model_dump() for f in filas]


def _cumple(fila: dict, *, emu=(), aporte=None, **columnas) -> bool:
    for columna, valores in columnas.items():
        visto = fila["provider_label" if columna == "provider" else columna]
        si = [v for v in valores if not v.startswith("!")]
        if (si and visto not in si) or f"!{visto}" in valores:
            return False
    en_emu = fila["emu_in_catalog"]
    se_aporta = fila["local_status"] in ("Disponible", "Subido", "Subiendo", "Parcial") and (
        en_emu == 0 or (en_emu == 1 and bool(fila["emu_aportes"])))
    return ((not emu or en_emu in [{"candidate": 0, "present": 1}[e] for e in emu])
            and (aporte != "yes" or se_aporta) and (aporte != "no" or (en_emu == 1 and not se_aporta)))


CASOS = [
    {"release_group": ["GRUPO"]}, {"release_group": ["grupo", "Ñandú"]}, {"release_group": ["!GRUPO"]},
    {"release_group": ["ñandú", "GRUPO", "!GRUPO"]}, {"release_group": ["No existe"]},
    {"resolution": ["2160p"]}, {"resolution": ["!1080p", "!2160p"]}, {"source": ["WEB-DL"]}, {"source": ["!BluRay"]},
    {"provider": [AMAZON]}, {"provider": [AMAZON, NETFLIX]}, {"provider": [f"!{NETFLIX}"]}, {"provider": ["No existe"]},
    {"provider": [f"!{AMAZON}"], "source": ["WEB-DL"], "resolution": ["2160p"]},
    {"emu": ["candidate"]}, {"emu": ["candidate", "present"]}, {"aporte": "yes"}, {"aporte": "no"},
    {"aporte": "yes", "release_group": ["!GRUPO"]},
]


@pytest.mark.parametrize("ignore_specials", [True, False])
@pytest.mark.parametrize("caso", CASOS, ids=str)
def test_el_sql_filtra_por_lo_mismo_que_enseña_la_lista(biblioteca, caso, ignore_specials):
    esperadas = [f for f in _lo_que_enseña(biblioteca, ignore_specials) if _cumple(f, **caso)]
    filas = list_library(biblioteca, limit=-1, ignore_specials=ignore_specials, **caso)
    assert [f["id"] for f in filas] == [f["id"] for f in esperadas]
    assert count_library(biblioteca, ignore_specials=ignore_specials, **caso) == len(esperadas)
    assert list_library(biblioteca, limit=5, offset=3, ignore_specials=ignore_specials, **caso) == filas[3:8]
    # Agrupadas: cada una, por su película o serie.
    padres = dict(biblioteca.execute("SELECT id, parent_id FROM library_items WHERE item_type = 'season'"))
    raices = {f["id"] if f["parent_id"] is None else padres.get(f["parent_id"], f["parent_id"])
              for f in esperadas if not (ignore_specials and f["season_number"] == 0)}
    agrupadas, total = list_library_agrupada(biblioteca, limit=-1, ignore_specials=ignore_specials, **caso)
    assert {f["id"] for f in agrupadas} == raices and total == len(raices) == len(agrupadas)


def test_los_casos_dan_series_temporadas_y_archivos(biblioteca):
    """Que el cruce de arriba no sea de listas vacías."""
    for caso in ({"release_group": ["GRUPO"]}, {"provider": [NETFLIX]}, {"resolution": ["2160p"]}, {"aporte": "yes"}):
        assert {f["item_type"] for f in list_library(biblioteca, limit=-1, **caso)} == {
            "movie", "series", "season", "episode"}, caso


@pytest.mark.parametrize("consulta", [list_library, count_library, list_library_agrupada])
def test_los_capitulos_se_buscan_por_su_temporada_y_no_por_su_estado(biblioteca, consulta):
    """Sin estadísticas (la app no hace ANALYZE), SQLite elegía el índice de local_status para los capítulos de cada
    serie: leía todos los que hay en disco una vez por temporada y serie, y la lista tardaba más de 30 s."""
    ejecutadas = []
    biblioteca.set_trace_callback(ejecutadas.append)
    consulta(biblioteca, release_group=["GRUPO"], provider=[AMAZON], aporte="yes")
    biblioteca.set_trace_callback(None)
    sql = next(q for q in ejecutadas if "visible_provider(" in q)
    plan = [fila[3] for fila in biblioteca.execute(f"EXPLAIN QUERY PLAN {sql}")]
    assert any("SEARCH e USING INDEX idx_library_parent" in p for p in plan), plan
    assert any("SEARCH d USING INDEX idx_library_parent" in p for p in plan), plan   # los grupos excluidos
    assert not any("idx_library_status" in p for p in plan), plan


def test_un_grupo_oculto_no_sale_y_los_que_no_tienen_grupo_si(isolated_db):
    from emuwarez_uploadrr.database import connect, db_path, init_db

    conn = connect(db_path()); init_db(conn)
    for titulo, grupo in (("uno", "A"), ("dos", "B"), ("tres", None)):
        conn.execute(
            "INSERT INTO library_items (item_type, title, local_status, release_group) "
            "VALUES ('movie', ?, 'Disponible', ?)", (titulo, grupo))
    conn.commit()
    assert sorted(r["title"] for r in list_library(conn, release_group=["!B"])) == ["tres", "uno"]
    assert [r["title"] for r in list_library(conn, release_group=["A", "!B"])] == ["uno"]
