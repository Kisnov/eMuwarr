"""Duplicados del catálogo: una versión HDR o Dolby Vision mejora la SDR, y el pack de la temporada ya tiene el capítulo."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import set_state
from emuwarez_uploadrr.services.emu_catalog import (
    SYNC_COMPLETED_STATE_KEY,
    _hdr_del_nombre,
    catalogo_cubre,
    get_item_comparison,
    recompute_emu_catalog_status,
)
from tests.test_emu_comparison import _catalogo_con, _movie, db_conn  # noqa: F401 (fixture)

_FIXTURES_COMPARTIDAS = (db_conn,)


@pytest.mark.parametrize("nombre,esperado", [
    ("Peli (2020) 2160p WEB-DL DV HDR10 x265-G", {"DV", "HDR"}),
    ("Peli (2020) 2160p WEB-DL HDR10+DV x265-G", {"DV", "HDR"}),
    ("Peli (2020) 2160pDV WEB-DL x265-G", {"DV"}),
    ("Peli (2020) 2160p DoVi WEB-DL x265-G", {"DV"}),
    ("Peli (2020) 2160p HDR10Plus WEB-DL x265-G", {"HDR"}),
    ("Peli (2020) 2160p HLG HDTV x265-G", {"HDR"}),
    ("Adventure (2019) 2160p SDR WEB-DL x265-G", set()),
    ("", set()), (None, set()),
])
def test_hdr_del_nombre(nombre, esperado):
    assert _hdr_del_nombre(nombre) == esperado


def _comparar(conn, rango, *nombres):
    item = _movie(conn, "Película", tmdb_id=700, resolution="2160p", source="WEB-DL", video_codec="x265")
    conn.execute("UPDATE library_items SET dynamic_range = ? WHERE id = ?", (rango, item))
    for nombre in nombres:
        _catalogo_con(conn, 700, "2160p", "WEB-DL", nombre, codec="H.265")
    set_state(conn, SYNC_COMPLETED_STATE_KEY, "2026-01-01T00:00:00Z")
    conn.commit()
    return get_item_comparison(conn, item)


def test_una_version_hdr_mejora_la_sdr_y_lo_aporta(db_conn):
    c = _comparar(db_conn, "HDR10", "Película 2160p WEB-DL x265-G")
    assert c["matches"][0]["veredicto"] == "mejor"
    assert c["conclusion"]["nivel"] == "trump" and not c["conclusion"]["ya_lo_tiene"]
    assert c["aportes"] == [{"dim": "hdr", "detail": "HDR"}]


def test_la_sdr_frente_a_una_hdr_se_revisa_a_mano(db_conn):
    c = _comparar(db_conn, None, "Película 2160p WEB-DL DV HDR10 x265-G")
    assert c["matches"][0]["veredicto"] is None
    assert c["conclusion"]["nivel"] == "sin-comparar" and not c["conclusion"]["ya_lo_tiene"]


@pytest.mark.parametrize("rango, nombre", [("Dolby Vision", "Película 2160p WEB-DL HDR10 x265-G"),
                                           ("Dolby Vision / HDR10", "Película 2160p WEB-DL HDR10 x265-G"),
                                           ("HDR10", "Película 2160p WEB-DL DV x265-G")])
def test_un_hdr_distinto_se_revisa_a_mano(db_conn, rango, nombre):
    c = _comparar(db_conn, rango, nombre)
    assert c["matches"][0]["veredicto"] is None


def test_sin_resolucion_ni_source_un_hdr_distinto_no_es_duplicado(db_conn):
    item = _movie(db_conn, "Película", tmdb_id=701, resolution=None, source=None, video_codec="x265")
    _catalogo_con(db_conn, 701, "2160p", "WEB-DL", "Película 2160p WEB-DL HDR x265-G", codec="H.265")
    set_state(db_conn, SYNC_COMPLETED_STATE_KEY, "2026-01-01T00:00:00Z")
    db_conn.commit()
    c = get_item_comparison(db_conn, item)
    assert c["matches"][0]["veredicto"] is None and not c["conclusion"]["ya_lo_tiene"]


def test_la_sdr_sigue_siendo_duplicado_si_tambien_esta_la_sdr(db_conn):
    c = _comparar(db_conn, None, "Película 2160p WEB-DL x265-A", "Película 2160p WEB-DL HDR x265-B")
    assert [m["veredicto"] for m in c["matches"]] == ["igual", None]
    assert c["conclusion"]["ya_lo_tiene"]


def test_el_mismo_hdr_sigue_comparando_el_codec(db_conn):
    c = _comparar(db_conn, "HDR10", "Película 2160p WEB-DL HDR x265-G")
    assert c["matches"][0]["veredicto"] == "igual"


def _serie_con_capitulo(conn, *nombres):
    ins = ("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, tvdb_id, "
           "tmdb_id, season_number, episode_number, parent_id, resolution, source, video_codec, size_bytes, updated_at) "
           "VALUES (?, ?, 'Disponible', 'Sin petición', 'N/A', ?, ?, ?, ?, ?, '1080p', 'WEB-DL', 'H.264', 1, "
           "CURRENT_TIMESTAMP)")
    serie = conn.execute(ins, ("series", "Serie", "8", "9", None, None, None)).lastrowid
    temporada = conn.execute(ins, ("season", "Serie - Temporada 1", None, None, 1, None, serie)).lastrowid
    capitulo = conn.execute(ins, ("episode", "Serie S01E02", None, None, 1, 2, temporada)).lastrowid
    for nombre in nombres:
        conn.execute("INSERT INTO emu_catalog (tracker, torrent_id, category, tvdb_id, tmdb_id, season_number, "
                     "resolution, source, codec, has_spanish, size, name) VALUES ('emu', ?, 'Series', '8', '9', 1, "
                     "'1080p', 'WEB-DL', 'H.264', 1, 1, ?)", (nombre, nombre))
    set_state(conn, SYNC_COMPLETED_STATE_KEY, "2026-01-01T00:00:00Z")
    conn.commit()
    return capitulo


@pytest.mark.parametrize("pack", ["Serie S01 720p WEB-DL x264-G", "Serie S01-03 720p WEB-DL x264-G"])
def test_un_capitulo_cuya_temporada_esta_en_pack_ya_lo_tiene(db_conn, pack):
    capitulo = _serie_con_capitulo(db_conn, pack)
    c = get_item_comparison(db_conn, capitulo)
    assert [m["name"] for m in c["matches"]] == [pack]
    assert c["conclusion"]["nivel"] == "duplicado" and c["conclusion"]["ya_lo_tiene"]
    assert "pack de la temporada" in c["conclusion"]["texto"]
    assert catalogo_cubre(db_conn, capitulo, None, None)
    recompute_emu_catalog_status(db_conn)
    fila = db_conn.execute("SELECT emu_in_catalog, emu_aportes FROM library_items WHERE id = ?", (capitulo,)).fetchone()
    assert (fila["emu_in_catalog"], fila["emu_aportes"]) == (1, "[]")


@pytest.mark.parametrize("nombre", ["Serie S01E01 1080p WEB-DL x264-G", "Serie S01 Ep 5 1080p WEB-DL x264-G",
                                    "Serie S01 Capítulo 5 1080p WEB-DL x264-G"])
def test_otro_capitulo_suelto_no_es_el_pack(db_conn, nombre):
    capitulo = _serie_con_capitulo(db_conn, nombre)
    c = get_item_comparison(db_conn, capitulo)
    assert c["matches"] == [] and c["conclusion"] is None


def test_un_empate_de_hdr_en_la_temporada_es_sdr():
    from emuwarez_uploadrr.services.emu_catalog import _hdr_de_temporada
    assert _hdr_de_temporada([{"dynamic_range": "HDR10"}, {"dynamic_range": None}]) is None
    assert _hdr_de_temporada([{"dynamic_range": None}, {"dynamic_range": "HDR10"}]) is None
    assert _hdr_de_temporada([{"dynamic_range": "HDR10"}, {"dynamic_range": "Dolby Vision"}]) is None
    assert _hdr_de_temporada([{"dynamic_range": "HDR10"}] * 2 + [{"dynamic_range": None}]) == "HDR"
