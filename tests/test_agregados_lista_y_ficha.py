"""La lista y la ficha enseñan lo mismo de una serie o temporada: el agregado de sus capítulos (_batch_rollups)."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services.library import _batch_rollups
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.web.api.library import _to_lib_response


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "db.sqlite"); init_db(c)

    def fila(**k):
        return c.execute(f"INSERT INTO library_items ({','.join(k)}) VALUES ({','.join('?' * len(k))})",
                         list(k.values())).lastrowid

    for s, temporadas in enumerate(([0, 1, 2], [1], [0])):
        serie = fila(item_type="series", title=f"S{s}", local_status="Disponible", external_id=f"s{s}")
        for t in temporadas:
            temp = fila(item_type="season", title=f"S{s} T{t}", local_status="Disponible", parent_id=serie,
                        season_number=t, external_id=f"s{s}t{t}")
            for e in (1, 2):
                tiene = (s + t + e) % 3 != 0
                fila(item_type="episode", title=f"S{s}T{t}E{e}", parent_id=temp, season_number=t, episode_number=e,
                     external_id=f"s{s}t{t}e{e}", local_status="Disponible" if tiene else "Faltante",
                     nomenclature_status="Correcta" if e == 1 else "No adaptada",
                     path=f"/tv/S{s}/Season {t}/S{s}T{t}E{e}.{'1080p' if t else '720p'}.AMZN.WEB-DL.mkv" if tiene else None,
                     resolution="1080p" if t else "720p", source="WEB-DL", release_group=f"G{t}",
                     size_bytes=(t + 1) * 10**9 if tiene else None)
    c.commit()
    yield c
    c.close()


CAMPOS = ("local_status", "nomenclature_status", "size_bytes", "path", "provider", "resolution", "source",
          "release_group", "release_groups", "video_codec", "audio_codec", "audio_languages", "subtitle_languages")


def _fichas(conn, ignorar_especiales):
    """{título: (fila de la lista, ficha)} de todas las series y temporadas, solo con lo que se agrega."""
    set_setting(conn, "series.ignore_specials", "true" if ignorar_especiales else "false")
    filas = [dict(f) for f in conn.execute("SELECT * FROM library_items WHERE item_type IN ('series', 'season')")]
    lista = _batch_rollups(conn, [f["id"] for f in filas if f["item_type"] == "series"],
                           [f["id"] for f in filas if f["item_type"] == "season"], ignorar_especiales)

    def campos(respuesta):
        return {c: getattr(respuesta, c) for c in CAMPOS}

    return {f["title"]: (campos(_to_lib_response(f, conn, lista)), campos(_to_lib_response(f, conn))) for f in filas}


@pytest.mark.parametrize("ignorar_especiales", [True, False])
def test_la_lista_agrega_igual_que_la_ficha(conn, ignorar_especiales):
    for titulo, (fila, ficha) in _fichas(conn, ignorar_especiales).items():
        assert fila == ficha, titulo


def test_la_ficha_resume_los_capitulos_que_se_tienen(conn):
    temporada = _fichas(conn, True)["S0 T1"][1]
    assert (temporada["local_status"], temporada["nomenclature_status"]) == ("Parcial", "Parcial")
    assert (temporada["size_bytes"], temporada["path"]) == (2 * 10**9, "/tv/S0/Season 1")
    assert (temporada["provider"], temporada["resolution"], temporada["release_group"]) == ("AMZN", "1080p", "G1")


def test_la_ficha_de_la_serie_cuenta_los_especiales_solo_si_se_pide(conn):
    sin, con = _fichas(conn, True)["S0"][1], _fichas(conn, False)["S0"][1]
    assert (sin["size_bytes"], sin["resolution"], sin["release_groups"]) == (5 * 10**9, "1080p", ["G1", "G2"])
    assert (con["size_bytes"], con["resolution"], con["release_groups"]) == (7 * 10**9, None, ["G0", "G1", "G2"])
    assert sin["path"] == con["path"] == "/tv/S0"


def test_una_serie_sin_capitulos_que_contar_conserva_lo_guardado(conn):
    """S2 solo tiene especiales."""
    sin, con = _fichas(conn, True)["S2"][1], _fichas(conn, False)["S2"][1]
    assert (sin["local_status"], sin["size_bytes"], sin["path"]) == ("Disponible", None, None)
    assert (con["local_status"], con["size_bytes"], con["path"]) == ("Parcial", 10**9, "/tv/S2/Season 0")


def test_muchos_ids_no_topan_con_el_tope_de_parametros(conn):
    """En plano llegan todas las series y temporadas: no pueden ir de una en una como parámetro."""
    assert _batch_rollups(conn, list(range(10**6, 10**6 + 40000)), list(range(2 * 10**6, 2 * 10**6 + 40000)), True) == {}
    assert _batch_rollups(conn, [], [], True) == {}
