"""Duplicados del catálogo: una versión HDR o Dolby Vision mejora la SDR."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import set_state
from emuwarez_uploadrr.services.emu_catalog import (
    SYNC_COMPLETED_STATE_KEY,
    _hdr_del_nombre,
    get_item_comparison,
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


def test_un_dv_frente_a_un_hdr10_se_revisa_a_mano(db_conn):
    c = _comparar(db_conn, "Dolby Vision", "Película 2160p WEB-DL HDR10 x265-G")
    assert c["matches"][0]["veredicto"] is None


def test_la_sdr_sigue_siendo_duplicado_si_tambien_esta_la_sdr(db_conn):
    c = _comparar(db_conn, None, "Película 2160p WEB-DL x265-A", "Película 2160p WEB-DL HDR x265-B")
    assert [m["veredicto"] for m in c["matches"]] == ["igual", None]
    assert c["conclusion"]["ya_lo_tiene"]


def test_el_mismo_hdr_sigue_comparando_el_codec(db_conn):
    c = _comparar(db_conn, "HDR10", "Película 2160p WEB-DL HDR x265-G")
    assert c["matches"][0]["veredicto"] == "igual"

