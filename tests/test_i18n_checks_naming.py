"""English text of the naming proposal and season pack plan errors and warnings (services/nomenclature.py and
season_pack.py). The Spanish text is covered by test_season_pack.py and the nomenclature tests."""
from __future__ import annotations

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services.season_pack import (
    _fuente_del_pack, _spanish_errors, aviso_audio_sin_idioma_del_pack, build_season_pack_plan,
)
from tests.test_season_pack import _pack_con_proveedores_distintos, _seed_episode, _seed_series_season


def _open(isolated_db):
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def test_the_pack_warnings_and_errors_in_english():
    set_language("en")
    caps = [{"episode": {"episode_number": n}, "proposal": {"source": s}}
            for n, s in ((1, "WEB-DL"), (2, "BluRay"), (3, "BluRay"), (4, None))]
    fuente, aviso = _fuente_del_pack(caps)
    assert fuente == "BluRay"
    assert aviso == ("The episodes do not all come from the same source: WEB-DL (1), BluRay (2, 3), no source (4). "
                     "BluRay is proposed, the one in most episodes; if it is not that one, change it in Source.")
    assert _fuente_del_pack(caps, chosen="WEB-DL")[1] == (
        "The episodes do not all come from the same source: WEB-DL (1), BluRay (2, 3), no source (4). "
        "The pack name uses WEB-DL.")
    sin_castellano = [{"episode": {"episode_number": 3, "audio_languages": "eng", "subtitle_languages": ""}}]
    assert _spanish_errors(sin_castellano) == [
        "Episode 3 has no Castilian Spanish in the audio (eng) or in the subtitles (no subtitles detected)."]
    assert aviso_audio_sin_idioma_del_pack([1, 2]) == (
        "Episode(s) 1, 2: an audio track has no language (und) and the pack name does not include it. Choose its "
        "language next to the Audio field: it cannot be uploaded without it.")


def test_an_incomplete_season_in_english_offers_the_incomplete_fix(isolated_db):
    set_language("en")
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", available=False)
    _seed_episode(conn, season_id, number=2, title="One Piece S01E02", available=False)
    plan = build_season_pack_plan(season_id, conn=conn)
    conn.close()
    assert plan["errors"] == ["The season has no episode available."] and plan["fix"] is None
    set_language("es")
    conn = _open(isolated_db)
    _seed_episode(conn, season_id, number=3, title="One Piece S01E03")
    set_language("en")
    plan = build_season_pack_plan(season_id, conn=conn)
    conn.close()
    assert plan["errors"] == ["Incomplete season: 2 episode(s) are not Available (episode(s) 1, 2)."]
    assert plan["fix"] == "incomplete"


def test_different_providers_in_english_offer_the_provider_fix(isolated_db, tmp_path):
    set_language("en")
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_con_proveedores_distintos(conn, tmp_path), conn=conn)
    conn.close()
    assert "The episodes come from different providers (AMZN, NF): choose one in Provider." in plan["errors"]
    assert plan["fix"] == "provider"
