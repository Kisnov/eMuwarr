"""Tests for services/season_pack.py — one season-pack release for a whole
Temporada, ported from legacy.py::build_plan()'s season_pack branch, now
extended with: live progress, blocking (not warning) on an incomplete
season, cross-episode consistency validation, every episode already sharing
one folder, and the per-episode
read views (names/mediainfo/remux) backing the wizard.

conftest.py provides isolated_db (autouse) pointing CONFIG_DIR to a tmp dir.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from emuwarez_uploadrr.database import init_db, connect
from emuwarez_uploadrr.services import media_info_service
from emuwarez_uploadrr.services.season_pack import (
    build_season_pack_plan,
    get_season_plan_progress,
    get_season_episode_names,
    get_season_episode_mediainfo,
    get_season_episode_remux_previews,
    preview_season_pack_title,
    _sanitize_pack_folder_name,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _db(isolated_db):
    return isolated_db / "emuwarez_uploadrr.db"


def _open(isolated_db):
    conn = connect(_db(isolated_db))
    init_db(conn)
    return conn


def _seed_series_season(conn, *, series_title="One Piece", year=1999):
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status, updated_at)
           VALUES ('series', ?, ?, 'Parcial', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)""",
        (series_title, year),
    )
    series_id = cur.lastrowid
    cur = conn.execute(
        """INSERT INTO library_items
           (item_type, title, year, local_status, request_status, nomenclature_status, parent_id, season_number, updated_at)
           VALUES ('season', ?, ?, 'Parcial', 'Sin petición', 'N/A', ?, 1, CURRENT_TIMESTAMP)""",
        (f"{series_title} - Temporada 1", year, series_id),
    )
    season_id = cur.lastrowid
    conn.commit()
    return series_id, season_id


# subtitle_languages defaults to Castilian because a season pack now REQUIRES
# it on every episode (season_pack.py::_subtitle_errors) — an episode with no
# subtitle info is not a pack-eligible episode, so it can't be the default for
# tests that aren't about subtitles at all. The subtitle tests pass it
# explicitly.
def _seed_episode(conn, season_id, *, number, title, path=None, available=True, quality=None,
                   video_codec=None, audio_codec=None, audio_languages=None,
                   subtitle_languages="spa", source=None):
    status = "Disponible" if available else "Faltante"
    cur = conn.execute(
        """INSERT INTO library_items
           (item_type, title, year, local_status, request_status, nomenclature_status,
            parent_id, season_number, episode_number, path, quality,
            video_codec, audio_codec, audio_languages, subtitle_languages, source, updated_at)
           VALUES ('episode', ?, 1999, ?, 'Sin petición', 'No adaptada', ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
        (title, status, season_id, number, path, quality,
         video_codec, audio_codec, audio_languages, subtitle_languages, source),
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------------------
# build_season_pack_plan
# ---------------------------------------------------------------------------

def test_plan_not_found(isolated_db):
    conn = _open(isolated_db)
    plan = build_season_pack_plan(99999, conn=conn)
    assert plan["status"] == "blocked"
    assert "no encontrada" in plan["errors"][0].lower()
    conn.close()


def test_plan_blocked_no_available_episodes(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", available=False)
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "blocked"
    assert any("ningún episodio disponible" in e for e in plan["errors"])
    conn.close()


def test_plan_blocks_on_partial_season(isolated_db, tmp_path):
    # An incomplete season is a hard block now, not a warning — silently
    # uploading a partial season as if it were the whole thing is wrong.
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    src1 = tmp_path / "S01E01.mkv"
    src1.write_bytes(b"video")
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", path=str(src1), quality="WEBDL-1080p")
    _seed_episode(conn, season_id, number=2, title="One Piece S01E02", available=False)

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "blocked"
    assert any("incompleta" in e for e in plan["errors"])
    conn.close()


def test_el_pack_lleva_el_anio_de_estreno_de_la_temporada(isolated_db, tmp_path):
    # eMuwarez pide el año de la temporada, no el de la serie (One Piece es de 1999).
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i, fecha in ((1, "2005-03-06"), (2, "2005-03-13")):
        src = tmp_path / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        ep = _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src),
                           quality="WEBDL-1080p")
        conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?",
                     (f'{{"episode": {{"airDate": "{fecha}"}}}}', ep))
    conn.commit()

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["season_pack_title"].startswith("One Piece S01 2005 ")
    assert all(".2005." in ep["proposed_filename"] for ep in plan["episodes"])
    conn.close()


def test_plan_full_season_all_episodes_present(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i in (1, 2):
        src = tmp_path / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "valid"
    assert len(plan["episodes"]) == 2
    assert plan["season_pack_title"].startswith("One Piece S01")
    # All available episodes already share tmp_path — that becomes the pack folder.
    assert plan["pack_folder"] == str(tmp_path)
    # Cada capítulo lleva su propio nombre, con la extensión del archivo: el
    # que tendrá dentro de la carpeta del pack, en la de subidas.
    assert all(ep["nombre"] == ep["proposed_filename"] + ".mkv" for ep in plan["episodes"])
    filenames = {ep["proposed_filename"] for ep in plan["episodes"]}
    assert len(filenames) == 2
    conn.close()


def test_a_codec_mismatch_no_longer_blocks_it_just_empties_the_field(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    src1 = tmp_path / "S01E01.mkv"
    src1.write_bytes(b"video")
    src2 = tmp_path / "S01E02.mkv"
    src2.write_bytes(b"video")
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", path=str(src1),
                  quality="WEBDL-1080p", video_codec="AVC", audio_codec="DTS")
    _seed_episode(conn, season_id, number=2, title="One Piece S01E02", path=str(src2),
                  quality="WEBDL-1080p", video_codec="AVC", audio_codec="AC3")

    plan = build_season_pack_plan(season_id, conn=conn)

    # Antes esto bloqueaba. Sigue siendo la misma temporada: se sube, y el
    # códec simplemente no se anuncia, porque no hay uno solo que sea cierto.
    assert plan["status"] == "valid"
    conn.close()


def test_plan_valid_when_shared_folder(isolated_db, tmp_path):
    # Every available episode already lives in the same folder (the common
    # Sonarr/Radarr convention) — the pack works, renaming each episode in
    # place there.
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    season_dir = tmp_path / "Season 1"
    season_dir.mkdir()
    for i in (1, 2):
        src = season_dir / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "valid"
    assert plan["pack_folder"] == str(season_dir)
    conn.close()


def test_plan_blocked_when_episodes_scattered(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    dir1 = tmp_path / "dir1"; dir1.mkdir()
    dir2 = tmp_path / "dir2"; dir2.mkdir()
    src1 = dir1 / "S01E01.mkv"; src1.write_bytes(b"video")
    src2 = dir2 / "S01E02.mkv"; src2.write_bytes(b"video")
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", path=str(src1), quality="WEBDL-1080p")
    _seed_episode(conn, season_id, number=2, title="One Piece S01E02", path=str(src2), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "blocked"
    assert any("no están todos en la misma carpeta" in e for e in plan["errors"])
    conn.close()


def test_plan_tag_override_used_in_title(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    season_dir = tmp_path / "Season 1"
    season_dir.mkdir()
    for i in (1, 2):
        src = season_dir / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn, tag_override="MYTAG")

    assert plan["status"] == "valid"
    assert plan["release_tag"] == "MYTAG"
    assert plan["season_pack_title"].endswith("-MYTAG")
    conn.close()


def test_plan_title_includes_provider_with_source_override(isolated_db, tmp_path):
    """_build_season_pack_title() previously never combined provider with
    source at all — a season pack's title never showed AMZN/NF/DSNP… even
    when its source was WEB-DL from a specific platform, unlike a single
    movie/episode's own title builder."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    season_dir = tmp_path / "Season 1"
    season_dir.mkdir()
    for i in (1, 2):
        src = season_dir / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn, source_override="WEB-DL", provider_override="AMZN")

    assert plan["status"] == "valid"
    assert "AMZN WEB-DL" in plan["season_pack_title"]
    conn.close()


def test_plan_includes_source_comparison_from_first_episode(isolated_db, tmp_path):
    """Backs the wizard's Source field blinking "compare" link at the season
    level too (previously only shown once you opened "Ver MediaInfo")."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    season_dir = tmp_path / "Season 1"
    season_dir.mkdir()
    for i in (1, 2):
        src = season_dir / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    fake_comparison = {"from_name": "WEB-DL", "from_radarr": "WEB-DL", "from_mediainfo": "WEB-DL",
                        "mediainfo_confirmed": True, "agree": True, "engine": None}
    with patch("emuwarez_uploadrr.services.source_assistant.build_editable_nomenclature_fields",
               return_value={"source_comparison": fake_comparison}) as mocked:
        plan = build_season_pack_plan(season_id, conn=conn)

    assert mocked.call_count == 1
    assert plan["source_comparison"] == fake_comparison
    conn.close()


def test_plan_progress_reaches_total(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i in (1, 2, 3):
        src = tmp_path / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    build_season_pack_plan(season_id, conn=conn)

    progress = get_season_plan_progress(season_id)
    assert progress["done"] == 3
    assert progress["total"] == 3
    conn.close()


# ---------------------------------------------------------------------------
# El plan no toca la biblioteca: los nombres van a la carpeta de subidas
# ---------------------------------------------------------------------------

def test_el_plan_no_renombra_nada(isolated_db, tmp_path):
    """Los capítulos conservan el nombre de Sonarr: el de eMuwarez lo lleva su
    enlace en la carpeta de subidas (upload_queue)."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    season_dir = tmp_path / "Season 1"
    season_dir.mkdir()
    for i in (1, 2):
        src = season_dir / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "valid"
    assert sorted(p.name for p in season_dir.iterdir()) == ["S01E01.mkv", "S01E02.mkv"]
    assert {ep["source_path"] for ep in plan["episodes"]} == {str(season_dir / "S01E01.mkv"),
                                                             str(season_dir / "S01E02.mkv")}
    conn.close()


def test_el_source_y_el_tag_elegidos_solo_cambian_el_nombre_del_pack(isolated_db, tmp_path):
    """Cada capítulo conserva su source, y sin grupo de release va sin Tag."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    season_dir = tmp_path / "Season 1"
    season_dir.mkdir()
    for i in (1, 2):
        src = season_dir / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn, source_override="BluRay", tag_override="MYTAG")

    assert plan["status"] == "valid"
    assert plan["source"] == "BluRay"
    assert plan["season_pack_title"].endswith("-MYTAG")
    assert " BluRay " in plan["season_pack_title"]
    for ep in plan["episodes"]:
        assert "WEB-DL" in ep["nombre"] and "BluRay" not in ep["nombre"]
        assert "MYTAG" not in ep["nombre"] and "EMUWAREZ" not in ep["nombre"]
    conn.close()


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_cada_capitulo_de_la_lista_de_nombres_lleva_su_source_y_su_grupo(isolated_db, tmp_path):
    """«Ver nombre de todos los capítulos» dice lo mismo que el plan: el grupo de
    cada capítulo, y sin grupo, sin Tag (no el de Ajustes)."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i, (calidad, grupo) in enumerate((("Bluray-1080p", "GRUPO"), ("WEBDL-1080p", None)), start=1):
        src = tmp_path / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        ep = _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality=calidad)
        conn.execute("UPDATE library_items SET release_group = ? WHERE id = ?", (grupo, ep))
    conn.commit()

    con_grupo, sin_grupo = (e["torrent_name"] for e in get_season_episode_names(season_id, conn=conn)["episodes"])

    assert "BluRay" in con_grupo and con_grupo.endswith("-GRUPO")
    assert "WEB-DL" in sin_grupo and "-GRUPO" not in sin_grupo and "EMUWAREZ" not in sin_grupo
    conn.close()


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_get_season_episode_names_returns_one_entry_per_available_episode(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i in (1, 2):
        src = tmp_path / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src), quality="WEBDL-1080p")
    _seed_episode(conn, season_id, number=3, title="One Piece S01E03", available=False)

    result = get_season_episode_names(season_id, conn=conn)

    assert len(result["episodes"]) == 2
    for ep in result["episodes"]:
        assert ep["torrent_name"]
        assert ep["internal_mkv_title"]
    conn.close()


def test_get_season_episode_mediainfo_reports_unavailable_for_bad_path(isolated_db):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", path="/nope/does/not/exist.mkv")

    result = get_season_episode_mediainfo(season_id, conn=conn)

    assert len(result["episodes"]) == 1
    assert result["episodes"][0]["report"]["available"] is False
    conn.close()


def test_get_season_episode_mediainfo_prefers_prepared_path_over_stale_path(isolated_db, tmp_path):
    """Regression: this read a raw `path` (the Radarr/Sonarr-reported, ORIGINAL
    filename) that goes stale once nomenclature has already been applied once
    (e.g. a prior retry) — "Ver MediaInfo" showed the Source from the OLD
    name (e.g. "WEBRIP") while the real applied/uploaded name (which reads
    prepared_path, the current renamed file) showed something else entirely
    (e.g. "BluRay"). Every other per-episode reader in this module
    (nomenclature.py, mkv_remux.py) already prefers prepared_path — this one
    didn't."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    # `path` doesn't exist at all (simulating a stale, already-renamed-away
    # Radarr/Sonarr path) — only prepared_path points at a real file. If the
    # fix reads path instead, this must come back unavailable.
    stale_path = str(tmp_path / "One.Piece.S01E01.WEBRIP.mkv")
    current = tmp_path / "One Piece - S01E01 [1080p].mkv"
    current.write_bytes(b"fake")
    ep_id = _seed_episode(conn, season_id, number=1, title="One Piece S01E01", path=stale_path)
    conn.execute("UPDATE library_items SET prepared_path = ? WHERE id = ?", (str(current), ep_id))
    conn.commit()

    info = {"media": {"track": [
        {"@type": "General"},
        {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080"},
    ]}}
    with (
        patch.object(media_info_service, "mediainfo_available", return_value=True),
        patch.object(media_info_service.media_probe, "run_mediainfo_json", return_value=info),
    ):
        result = get_season_episode_mediainfo(season_id, conn=conn)

    assert result["episodes"][0]["report"]["available"] is True
    conn.close()


def test_get_season_episode_mediainfo_uses_radarr_source_not_just_bitrate_guess(isolated_db, tmp_path):
    """Regression: get_season_episode_mediainfo() called build_mediainfo_report()
    without radarr_source at all, so the Source row's "eMuwarez" column
    skipped straight from "nombre del archivo" to the bitrate tool's own
    estimate — disagreeing with the actually-applied nomenclature, which
    DOES fall back to Radarr/Sonarr before the bitrate tool
    (nomenclature.py::_infer_source_from_item). Real case (Los Tudor S02,
    2026-07-30): showed "WEBRip" here while the real season title said
    "BluRay"."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    # No source token in the filename, so the name-based check alone can't
    # resolve anything — it has to fall back to Radarr/Sonarr's own value.
    src = tmp_path / "Los_Tudor_2x05_1080p.mkv"
    src.write_bytes(b"video")
    _seed_episode(conn, season_id, number=5, title="Los Tudor 2x05", path=str(src), source="BluRay")

    info = {"media": {"track": [
        {"@type": "General"},
        {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080"},
    ]}}
    with (
        patch.object(media_info_service, "mediainfo_available", return_value=True),
        patch.object(media_info_service.media_probe, "run_mediainfo_json", return_value=info),
        patch("emuwarez_uploadrr.services.source_engine.analyze_for_app", return_value=None),
        patch("emuwarez_uploadrr.services.source_engine.winning_app_source", return_value="WEBRip"),
    ):
        result = get_season_episode_mediainfo(season_id, conn=conn)

    source_row = next(r for r in result["episodes"][0]["report"]["rows"] if r["field"] == "Source")
    assert source_row["emu"] == "BluRay"
    conn.close()


def test_get_season_episode_mediainfo_computes_source_comparison_once_and_shares_it(isolated_db, tmp_path):
    """A season pack can only reach this screen once every episode already
    agrees on source (build_season_pack_plan's consistency check blocks the
    upload otherwise) — so the name/Radarr/MediaInfo cross-check (the
    "Internal Source Tool" blinking link) is computed once, from the first
    available episode, and reused for every episode instead of re-running
    the engine's analysis per chapter."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i in (1, 2):
        src = tmp_path / f"S01E0{i}.mkv"
        src.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(src))

    fake_comparison = {"from_name": "BluRay", "from_radarr": "BluRay", "from_mediainfo": "BluRay",
                        "mediainfo_confirmed": True, "agree": True, "engine": None}
    info = {"media": {"track": [{"@type": "Video", "Format": "AVC"}]}}
    with (
        patch("emuwarez_uploadrr.services.source_assistant.build_editable_nomenclature_fields",
              return_value={"source_comparison": fake_comparison}) as mocked_fields,
        patch.object(media_info_service, "mediainfo_available", return_value=True),
        patch.object(media_info_service.media_probe, "run_mediainfo_json", return_value=info),
    ):
        result = get_season_episode_mediainfo(season_id, conn=conn)

    assert mocked_fields.call_count == 1
    assert len(result["episodes"]) == 2
    assert result["episodes"][0]["source_comparison"] == fake_comparison
    assert result["episodes"][1]["source_comparison"] == fake_comparison
    conn.close()


def test_get_season_episode_remux_previews_one_per_episode(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    src = tmp_path / "S01E01.mkv"
    src.write_bytes(b"not a real mkv")
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", path=str(src), quality="WEBDL-1080p")

    result = get_season_episode_remux_previews(season_id, conn=conn)

    assert len(result["episodes"]) == 1
    assert "plan" in result["episodes"][0]
    conn.close()


def test_episode_display_title_matches_canonical_format(isolated_db, tmp_path):
    """"Ver MediaInfo"/"Ver Pistas" accordion headers must use the exact same
    "Serie (Año) - SxxEyy - Título" format Biblioteca/Subidas/Peticiones
    already use (library.py's content_display_title + episode_own_name) —
    previously they showed the raw stored title verbatim instead."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn, series_title="One Piece", year=1999)
    src1 = tmp_path / "S01E05.mkv"
    src1.write_bytes(b"video")
    _seed_episode(
        conn, season_id, number=5,
        title="One Piece S01E05 - El Placer De Su Majestad",
        path=str(src1), quality="WEBDL-1080p",
    )

    mi_result = get_season_episode_mediainfo(season_id, conn=conn)
    remux_result = get_season_episode_remux_previews(season_id, conn=conn)

    expected = "One Piece (1999) - S01E05 - El Placer De Su Majestad"
    assert mi_result["episodes"][0]["display_title"] == expected
    assert remux_result["episodes"][0]["display_title"] == expected
    conn.close()


def test_episode_names_selector_uses_the_short_canonical_title(isolated_db, tmp_path):
    """El desplegable de "Ver nombre de todos los capítulos" usa el mismo
    título que las cabeceras de Ver MediaInfo y Ver Pistas, para que las tres
    pantallas nombren igual al mismo capítulo."""
    from emuwarez_uploadrr.services.season_pack import get_season_episode_names
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn, series_title="One Piece", year=1999)
    src = tmp_path / "S01E05.mkv"
    src.write_bytes(b"video")
    _seed_episode(
        conn, season_id, number=5,
        title="One Piece S01E05 - El Placer De Su Majestad",
        path=str(src), quality="WEBDL-1080p",
    )

    result = get_season_episode_names(season_id, conn=conn)
    assert result["episodes"][0]["display_title"] == "One Piece (1999) - S01E05 - El Placer De Su Majestad"
    conn.close()


# ---------------------------------------------------------------------------
# preview_season_pack_title — cheap live-preview while editing Source/
# Proveedor/Tag in the wizard (no DB/disk I/O at all).
# ---------------------------------------------------------------------------

def _pack_de_dos(conn, tmp_path, **por_capitulo):
    """Dos capítulos iguales salvo las columnas de `por_capitulo` (listas)."""
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    for i in (1, 2):
        f = folder / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        ep = _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                           quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                           audio_languages="spa", source="WEB-DL")
        for col, valores in por_capitulo.items():
            conn.execute(f"UPDATE library_items SET {col} = ? WHERE id = ?", (valores[i - 1], ep))
    conn.commit()
    return season_id


def test_un_pack_con_fuentes_distintas_avisa_y_se_puede_subir(isolated_db, tmp_path):
    """Decidido por Gabriel: capítulos BluRay y WEB-DL no bloquean el pack. Se
    avisa de qué capítulo trae qué, y el título usa la fuente que quede en
    Source (por defecto, la primera de las que empatan)."""
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path, source=["WEB-DL", "BluRay"])
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert plan["warnings"] == [
        "Los capítulos no vienen todos de la misma fuente: WEB-DL (1), BluRay (2). Se propone "
        "WEB-DL, la primera de las que empatan; si no es esa, cámbiala en Source."]
    assert " WEB-DL " in plan["season_pack_title"]

    # Elegir otra en Source cambia el nombre del pack; los capítulos siguen con la suya y el aviso sigue.
    elegida = build_season_pack_plan(season_id, conn=conn, source_override="BluRay")
    assert elegida["warnings"] == ["Los capítulos no vienen todos de la misma fuente: WEB-DL (1), BluRay (2). "
                                   "El nombre del pack lleva BluRay."]
    assert " BluRay " in elegida["season_pack_title"]
    assert ["WEB-DL" in e["nombre"] for e in elegida["episodes"]] == [True, False]
    conn.close()


def test_los_capitulos_de_un_pack_bloqueado_se_pueden_subir_uno_a_uno(isolated_db, tmp_path):
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path, dynamic_range=["HDR10", None], subtitle_languages=["spa", "spa"])
    assert build_season_pack_plan(season_id, conn=conn)["status"] == "blocked"

    for (episode_id,) in conn.execute("SELECT id FROM library_items WHERE parent_id = ?", (season_id,)).fetchall():
        failed = [c for c in run_upload_checks(conn, episode_id)["checks"] if c["status"] == "fail"]
        assert not any(c["id"] == "spanish" for c in failed), failed
        assert not any("temporada" in (c.get("message") or "").lower() for c in failed), failed
    conn.close()


def test_la_fuente_del_pack_es_la_de_mas_capitulos():
    from emuwarez_uploadrr.services.season_pack import _fuente_del_pack
    caps = [{"episode": {"episode_number": n}, "proposal": {"source": s}}
            for n, s in ((1, "WEB-DL"), (2, "BluRay"), (3, "BluRay"), (4, None))]
    fuente, aviso = _fuente_del_pack(caps)
    assert fuente == "BluRay"
    assert aviso == ("Los capítulos no vienen todos de la misma fuente: WEB-DL (1), BluRay (2, 3), "
                     "sin fuente (4). Se propone BluRay, la de más capítulos; si no es esa, cámbiala en Source.")


def test_un_pack_con_hdr_y_sdr_se_bloquea(isolated_db, tmp_path):
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_de_dos(conn, tmp_path, dynamic_range=["HDR10", None]), conn=conn)
    assert plan["status"] == "blocked"
    assert any("HDR/DV distinto (sin HDR)" in e for e in plan["errors"]), plan["errors"]
    conn.close()


def test_un_pack_con_proveedores_distintos_se_bloquea(isolated_db, tmp_path):
    """El título decía el proveedor del primer capítulo aunque otro fuera de NF."""
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path)
    for i, nombre in ((1, "S01E01.AMZN.WEB-DL.mkv"), (2, "S01E02.NF.WEB-DL.mkv")):
        viejo = tmp_path / "One Piece" / "Season 1" / f"S01E0{i}.mkv"
        nuevo = viejo.with_name(nombre)
        viejo.rename(nuevo)
        conn.execute("UPDATE library_items SET path = ? WHERE path = ?", (str(nuevo), str(viejo)))
    conn.commit()
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "blocked"
    assert any("proveedores distintos (AMZN, NF)" in e for e in plan["errors"]), plan["errors"]
    conn.close()


def test_el_titulo_del_pack_lleva_el_hdr_de_sus_capitulos(isolated_db, tmp_path):
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_de_dos(conn, tmp_path, dynamic_range=["HDR10", "HDR10"]), conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert "WEB-DL HDR x264" in plan["season_pack_title"]
    assert plan["dynamic_range"] == "HDR"
    conn.close()


def test_el_pack_se_escribe_igual_que_sus_capitulos():
    """2160p lleva "4K UHD" y el DV/HDR va delante del códec, como en cada
    capítulo; y «Fate/Zero» se queda en «Fate Zero», no «FateZero»."""
    result = preview_season_pack_title({
        "title": "Fate/Zero", "year": 2011, "season_number": 1, "resolution": "2160p",
        "source": "WEB-DL", "provider": "NF", "dynamic_range": "Dolby Vision / SMPTE ST 2086",
        "video_codec": "HEVC", "audio_summary": "ESP-JPN DD+ 5.1", "subtitle_summary": "SUBS",
        "tag": "EMUWAREZ",
    })
    assert result["torrent_name"] == (
        "Fate Zero S01 2011 2160p 4K UHD NF WEB-DL DV HDR HEVC ESP-JPN DD+ 5.1 SUBS-EMUWAREZ")


def test_un_pack_con_un_nombre_demasiado_largo_se_bloquea(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path)
    plan = build_season_pack_plan(season_id, conn=conn, title_override="Título larguísimo " * 14)
    assert plan["status"] == "blocked"
    assert any("255" in e for e in plan["errors"]), plan["errors"]
    conn.close()


def test_la_carpeta_del_pack_no_lleva_caracteres_que_windows_rechaza():
    assert _sanitize_pack_folder_name(r'Anacleto: ¿Quién? S01 "x" a|b*c<d>e/f\g.') == (
        "Anacleto ¿Quién S01 x a b c d e f g")


def test_preview_season_pack_title_basic():
    result = preview_season_pack_title({
        "title": "One Piece", "year": 1999, "season_number": 1,
        "resolution": "1080p", "source": "BluRay", "video_codec": "x264",
        "audio_summary": "DUAL DD 5.1", "subtitle_summary": "SUBS", "tag": "CCX94",
    })
    assert result == {"torrent_name": "One Piece S01 1999 1080p BluRay x264 DUAL DD 5.1 SUBS-CCX94"}


def test_preview_season_pack_title_combines_provider_with_web_dl_source():
    result = preview_season_pack_title({
        "title": "One Piece", "season_number": 1,
        "source": "WEB-DL", "provider": "AMZN", "video_codec": "x264", "tag": "CCX94",
    })
    assert "AMZN WEB-DL" in result["torrent_name"]


def test_preview_season_pack_title_no_season_number_omits_sxx():
    result = preview_season_pack_title({"title": "Movie-ish", "source": "BluRay"})
    assert "S0" not in result["torrent_name"]
    assert result["torrent_name"].startswith("Movie-ish")


# ---------------------------------------------------------------------------
# Subtitles: the one property a pack does NOT require to match across episodes
# ---------------------------------------------------------------------------

def _seed_pack(conn, tmp_path, subs_per_episode, audio="spa / eng"):
    """A complete, otherwise-consistent 2-episode season in a shared folder,
    with the given subtitle_languages per episode. `audio` is shared by every
    episode."""
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    for i, subs in enumerate(subs_per_episode, start=1):
        f = folder / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages=audio, subtitle_languages=subs, source="WEB-DL")
    return season_id


def test_pack_allowed_when_episodes_have_different_subtitles_but_all_castilian(isolated_db, tmp_path):
    """The point of the exception: eMuwarez takes the pack even though episode 1
    also carries English subs and episode 2 doesn't."""
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, ["spa / eng", "spa"])
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] != "blocked", plan["errors"]
    assert not any("subtítulo" in e.lower() for e in plan["errors"])
    conn.close()


def test_pack_blocked_when_an_episode_has_no_castilian_subtitles(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, ["spa", "eng"], audio="eng")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "blocked"
    assert any("castellano ni en el audio" in e for e in plan["errors"])
    # Names the offending episode, not just "something is wrong".
    assert any("capítulo 2" in e for e in plan["errors"])
    conn.close()


def test_pack_blocked_when_an_episode_has_no_subtitles_at_all(isolated_db, tmp_path):
    """"We never read its subtitles" is not evidence that the rule is met."""
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, ["spa", None], audio="eng")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "blocked"
    assert any("sin subtítulos detectados" in e for e in plan["errors"])
    conn.close()


def test_castilian_audio_makes_subtitles_unnecessary(isolated_db, tmp_path):
    """A dubbed pack with NO subtitle tracks at all is valid: the tracker only
    wants Castilian present, and the audio already carries it."""
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, [None, None], audio="spa / eng")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] != "blocked", plan["errors"]
    conn.close()


def test_latin_only_audio_does_not_exempt_from_subtitles(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, [None, None], audio="es-419")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "blocked"
    assert any("castellano ni en el audio" in e for e in plan["errors"])
    conn.close()


def test_different_audio_languages_are_summed_not_blocked(isolated_db, tmp_path):
    """Un capítulo con una pista de audio extra ya no tumba el pack: el pack
    CONTIENE los dos idiomas, así que el nombre los anuncia los dos — pero
    marcándolo CUSTOM, porque el inglés solo está en uno de los dos capítulos
    y decir DUAL a secas prometería que está en todos."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    for i, audio in enumerate(["spa / eng", "spa"], start=1):
        f = folder / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages=audio, subtitle_languages="spa", source="WEB-DL")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid"
    titulo = plan["season_pack_title"]
    # Los dos idiomas se anuncian, pero explícitos y con el aviso: DUAL diría
    # que los dos capítulos traen castellano e inglés, y no es verdad.
    assert "ESP-ENG" in titulo and "DUAL" not in titulo, titulo
    assert "CUSTOM" in titulo, titulo
    assert plan["custom"] is True
    conn.close()


def _seed_resoluciones(conn, tmp_path, qualities):
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    for i, quality in enumerate(qualities, start=1):
        f = folder / f"S01E{i:02d}.mkv"
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E{i:02d}", path=str(f),
                      quality=quality, video_codec="x264", audio_codec="AC3",
                      audio_languages="spa", subtitle_languages="spa", source="WEB-DL")
    return season_id


def test_a_resolution_mismatch_only_warns(isolated_db, tmp_path):
    """Un DVD con capítulos a 480p y otros a 540p es la misma temporada: el
    pack se puede subir, con un aviso que dice qué capítulo tiene cada una, y
    el nombre lleva la de más capítulos."""
    conn = _open(isolated_db)
    season_id = _seed_resoluciones(conn, tmp_path, ["WEBDL-720p", "WEBDL-1080p", "WEBDL-1080p"])
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert not any("resolución" in e for e in plan["errors"]), plan["errors"]
    aviso = next(w for w in plan["warnings"] if "resolución" in w)
    assert "720p (1)" in aviso and "1080p (2, 3)" in aviso, aviso
    assert "la de más capítulos" in aviso, aviso
    assert " 1080p " in plan["season_pack_title"], plan["season_pack_title"]
    conn.close()


def test_a_resolution_tie_takes_the_first_episodes(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _seed_resoluciones(conn, tmp_path, ["WEBDL-720p", "WEBDL-1080p"])
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert any("la primera de las que empatan" in w for w in plan["warnings"]), plan["warnings"]
    assert " 720p " in plan["season_pack_title"], plan["season_pack_title"]
    conn.close()


def test_a_matching_resolution_does_not_warn(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _seed_resoluciones(conn, tmp_path, ["WEBDL-1080p", "WEBDL-1080p"])
    plan = build_season_pack_plan(season_id, conn=conn)
    assert not any("resolución" in w for w in plan["warnings"]), plan["warnings"]
    conn.close()


def test_latin_only_subtitles_satisfy_the_rule(isolated_db, tmp_path):
    """Gabriel, 2026-12-18: Latin American subtitles count for eMuwarez; only the audio has to be Castilian."""
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, ["spa", "es-419"], audio="eng")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] != "blocked" and plan["errors"] == [], plan["errors"]
    conn.close()


def test_a_pack_needs_the_subtitles_its_files_really_have(isolated_db, tmp_path, monkeypatch):
    """Sonarr still lists English subtitles that one episode's file no longer has: InfinityHD needs them in all."""
    from emuwarez_uploadrr.services.season_pack import reglas_del_pack
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, ["eng", "eng"], audio="jpn")
    conn.execute("UPDATE library_items SET original_language = 'Japanese'")
    season = dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (season_id,)).fetchone())
    paths = [r[0] for r in conn.execute("SELECT path FROM library_items WHERE item_type = 'episode' ORDER BY id")]
    read = {p: {"audio_languages": "jpn", "subtitle_languages": "eng"} for p in paths}
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: read.get(p))
    assert reglas_del_pack(season, "ihd", conn).permitido
    read[paths[1]]["subtitle_languages"] = None
    assert not reglas_del_pack(season, "ihd", conn).permitido
    conn.close()


def test_an_episode_whose_file_has_latin_audio_blocks_the_pack(isolated_db, tmp_path, monkeypatch):
    """Sonarr reports es-419 audio as "spa": the pack reads each episode's file, as a single file's upload does."""
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, [None, None], audio="spa")
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "LAT", "subtitle_languages": None} if p.endswith("E02.mkv")
                        else {"audio_languages": "ESP", "subtitle_languages": None})
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "blocked"
    assert plan["errors"] == ["El capítulo 2 no tiene castellano ni en el audio (LAT) ni en los subtítulos "
                              "(sin subtítulos detectados)."], plan["errors"]
    conn.close()


def test_pack_rules_without_reading_keep_sonarr_s_audio(isolated_db, tmp_path, monkeypatch):
    """A list judged without reading any video (also_upload.candidates) doesn't run MediaInfo on every episode."""
    from emuwarez_uploadrr.services.season_pack import reglas_del_pack
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, [None, None], audio="spa")
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: pytest.fail("no video is read"))
    season = dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (season_id,)).fetchone())
    assert reglas_del_pack(season, "emu", conn, read_file=False).permitido
    conn.close()


# ---------------------------------------------------------------------------
# Cancelling an in-flight plan (the wizard was closed)
# ---------------------------------------------------------------------------

def test_plan_stops_early_when_cancelled(isolated_db, tmp_path, monkeypatch):
    """Building a plan is one real nomenclature proposal per episode. Closing
    the wizard has to stop that work, not just stop waiting for it."""
    import emuwarez_uploadrr.services.season_pack as sp

    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, ["spa"] * 6)

    real_build = sp.build_nomenclature_proposal
    built = []

    def counting_build(item_id, **kwargs):
        built.append(item_id)
        if len(built) == 2:            # user closes the wizard mid-build
            sp.request_season_plan_cancel(season_id)
        return real_build(item_id, **kwargs)

    monkeypatch.setattr(sp, "build_nomenclature_proposal", counting_build)
    plan = sp.build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "cancelled"
    assert plan["errors"] == []          # not a failure, nothing to report
    # Stopped at the next boundary instead of grinding through all 6.
    assert len(built) == 2, built
    # Y sin dejar su avance a medias: el asistente sigue el del plan siguiente desde antes de pedirlo.
    assert sp.get_season_plan_progress(season_id) == {"done": 0, "total": 0, "current_title": None}
    conn.close()


def test_cancel_flag_does_not_leak_into_the_next_plan(isolated_db, tmp_path):
    """A stale flag would make the next season the user opens return
    'cancelled' immediately, for no visible reason."""
    from emuwarez_uploadrr.services.season_pack import (
        build_season_pack_plan, request_season_plan_cancel,
    )
    conn = _open(isolated_db)
    season_id = _seed_pack(conn, tmp_path, ["spa", "spa"])
    request_season_plan_cancel(season_id)
    build_season_pack_plan(season_id, conn=conn)          # consumes the flag
    plan = build_season_pack_plan(season_id, conn=conn)   # must run normally
    assert plan["status"] != "cancelled"
    conn.close()


def test_cancel_endpoint_is_safe_with_nothing_running(client, auth_headers):
    r = client.post("/api/library/season/12345/pack-preview/cancel", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "cancelling"


def test_un_pack_con_codecs_de_video_distintos_avisa_y_no_bloquea(isolated_db, tmp_path):
    """Lo recomendable es que coincidan, pero no está prohibido: el pack se sube
    y el nombre lleva el códec de más capítulos."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    for i, codec in enumerate(["x264", "x265", "x265"], start=1):
        f = folder / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        _seed_episode(
            conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
            quality="WEBDL-1080p", video_codec=codec, audio_codec="AC3",
            audio_languages="spa", subtitle_languages="spa", source="WEB-DL",
        )

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "valid", plan["errors"]
    assert plan["video_codec"] == "x265"
    assert " x265 " in plan["season_pack_title"] and "x264" not in plan["season_pack_title"]
    aviso = next(w for w in plan["warnings"] if "códec de vídeo" in w)
    assert "x264 (1), x265 (2, 3)" in aviso and "lleva x265, el de más capítulos" in aviso
    conn.close()


def test_si_los_codecs_de_video_empatan_el_pack_lleva_el_del_primer_capitulo(isolated_db, tmp_path):
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    for i, codec in enumerate(["x264", "x265"], start=1):
        f = folder / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        _seed_episode(
            conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
            quality="WEBDL-1080p", video_codec=codec, audio_codec="AC3",
            audio_languages="spa", subtitle_languages="spa", source="WEB-DL",
        )

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "valid", plan["errors"]
    assert plan["video_codec"] == "x264"
    assert any("lleva x264, el primero de los que empatan" in w for w in plan["warnings"]), plan["warnings"]
    conn.close()


def test_pack_fields_are_emptied_when_they_differ_and_audios_are_summed(isolated_db, tmp_path):
    """El nombre del pack, con capítulos que ya no tienen por qué coincidir:

    - los idiomas de audio se SUMAN, porque el pack contiene los dos, y el
      pack se marca CUSTOM cuando no todos los capítulos traen lo mismo;
    - lo que no tiene que coincidir y difiere se queda FUERA, porque
      anunciar uno solo sería mentir y anunciar los dos no describe nada.
    """
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn, series_title="One Piece", year=1999)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    # Lo que varía son los idiomas.
    datos = [("x264", "WEB-DL", "spa"), ("x264", "WEB-DL", "spa / eng")]
    for i, (codec, source, audio) in enumerate(datos, start=1):
        f = folder / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec=codec, audio_codec="AC3",
                      audio_languages=audio, subtitle_languages="spa", source=source)

    plan = build_season_pack_plan(season_id, conn=conn)
    titulo = plan["season_pack_title"]
    assert plan["status"] == "valid", plan["errors"]

    # La resolución sí, que es lo único obligatorio.
    assert "1080p" in titulo, titulo
    assert "WEB-DL x264" in titulo, titulo
    # Y los idiomas sumados, explícitos y con CUSTOM: el inglés solo está en
    # el segundo capítulo, así que DUAL a secas prometería de más.
    assert "ESP-ENG" in titulo and "DUAL" not in titulo, titulo
    assert "CUSTOM" in titulo, titulo
    conn.close()


def test_rollup_all_sums_what_the_episodes_have(isolated_db, tmp_path):
    """La ficha de una temporada enseña TODO lo que hay debajo ("x264, x265"),
    no un guion. Las columnas de la fila siguen guardando el valor único o
    NULL."""
    from emuwarez_uploadrr.services.library import rollup_all_values
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i, (codec, source) in enumerate([("x264", "WEB-DL"), ("x265", "BluRay"), ("x264", "WEB-DL")], start=1):
        f = tmp_path / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        ep_id = _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                              quality="WEBDL-1080p", video_codec=codec, audio_codec="AC3",
                              audio_languages="spa", subtitle_languages="spa", source=source)
        # El sembrador guarda `quality`, no `resolution`: aquí interesa la
        # columna que la ficha enseña.
        conn.execute("UPDATE library_items SET resolution = '1080p' WHERE id = ?", (ep_id,))
    conn.commit()

    season = dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (season_id,)).fetchone())
    todos = rollup_all_values(conn, season)

    assert todos["video_codec"] == "x264, x265"      # sin repetir el x264 del tercero
    assert todos["source"] == "WEB-DL, BluRay"
    assert todos["resolution"] == "1080p"            # coinciden: un solo valor
    # Y la columna de la fila NO se toca: sigue siendo la señal de acuerdo.
    assert season["video_codec"] is None
    conn.close()


def test_rollup_all_merges_languages_instead_of_listing_them(isolated_db, tmp_path):
    """Un capítulo ya guarda varios idiomas en un mismo campo ("jpn/spa"), así
    que tratarlos como un valor entero daba "jpn/spa, jpn/spa/eng": el mismo
    idioma repetido y nada legible. Se funden en una sola lista."""
    from emuwarez_uploadrr.services.library import rollup_all_values
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i, (audio, subs) in enumerate([("jpn/spa", "spa"), ("jpn/spa/eng", "spa/eng")], start=1):
        f = tmp_path / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages=audio, subtitle_languages=subs, source="WEB-DL")

    season = dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (season_id,)).fetchone())
    todos = rollup_all_values(conn, season)

    assert todos["audio_languages"] == "jpn, spa, eng"
    assert todos["subtitle_languages"] == "spa, eng"
    # Los campos de un solo valor NO se parten: un códec no es una lista.
    assert todos["video_codec"] == "x264"
    conn.close()


def test_rollup_all_is_none_for_a_movie(isolated_db, tmp_path):
    """Una película no resume nada: sus valores son los suyos."""
    from emuwarez_uploadrr.services.library import rollup_all_values
    conn = _open(isolated_db)
    assert rollup_all_values(conn, {"id": 1, "item_type": "movie"}) is None
    conn.close()


def test_the_dashboard_only_counts_seasons_that_could_really_be_packed(isolated_db, tmp_path):
    """La tarjeta Contenido único y Recomendaciones no pueden ofrecer una
    temporada que la subida va a rechazar."""
    from emuwarez_uploadrr.services.library import get_dashboard_summary
    conn = _open(isolated_db)
    conn.execute("INSERT INTO library_items (title, item_type, local_status, emu_in_catalog) "
                 "VALUES ('Serie', 'series', 'Disponible', 1)")
    series_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    casos = [
        ("Sube",              "1080p", "x264", 1),
        ("Resol. mezclada",   None,    "x264", 1),   # solo avisa: sí cuenta
        ("Códec mezclado",    "1080p", None,   1),   # solo avisa: sí cuenta
        ("Sin castellano",    "1080p", "x264", 0),
    ]
    for titulo, res, codec, spanish in casos:
        conn.execute(
            "INSERT INTO library_items (title, item_type, local_status, emu_in_catalog, parent_id, "
            "resolution, video_codec, has_spanish_ok) VALUES (?, 'season', 'Disponible', 0, ?, ?, ?, ?)",
            (titulo, series_id, res, codec, spanish))
    conn.commit()

    assert get_dashboard_summary(conn)["unique_seasons"] == 3
    conn.close()


def test_rollup_all_returns_provider_codes_not_a_joined_string(isolated_db, tmp_path):
    """La ficha pinta un ProviderTag por proveedor, con su icono y su nombre
    completo, y para eso necesita los códigos sueltos. Pegarlos en "AMZN, NF"
    obligaba a enseñarlos en texto pelado, sin icono."""
    from emuwarez_uploadrr.services.library import rollup_all_values
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    for i, ruta in enumerate(["/data/S01E01.AMZN.WEB-DL.mkv", "/data/S01E02.NF.WEB-DL.mkv"], start=1):
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=ruta,
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages="spa", subtitle_languages="spa", source="WEB-DL")

    season = dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (season_id,)).fetchone())
    todos = rollup_all_values(conn, season)

    codigos = todos.get("provider_codes")
    assert isinstance(codigos, list), todos
    assert set(codigos) == {"AMZN", "NF"}, codigos
    conn.close()


# --- La suma de audios del pack y el CUSTOM -------------------------------
# Se prueba _aggregate_pack_audio directamente, con la pista de cada idioma ya
# leída: montar MKVs reales con 3 pistas por capítulo para comprobar una regla
# de texto costaría minutos y no probaría nada más.

def _audios(monkeypatch, capitulos: list[dict]):
    from emuwarez_uploadrr.services import season_pack as sp
    monkeypatch.setattr(sp, "_episode_audio_by_language", lambda ep, conn, idiomas=None: ep)
    return sp._aggregate_pack_audio([{"episode": c} for c in capitulos])


def test_an_audio_every_episode_has_is_named_without_custom(monkeypatch):
    """Si todos los capítulos traen la misma pista, nombrarla no miente."""
    texto, custom = _audios(monkeypatch, [
        {"ESP": "DD+ 5.1", "ENG": "TrueHD Atmos 7.1"},
        {"ESP": "DD+ 5.1", "ENG": "TrueHD Atmos 7.1"},
    ])
    assert custom is False
    # De mejor a peor, igual que dentro de un capítulo.
    assert texto == "ENG TrueHD Atmos 7.1 ESP DD+ 5.1"


def test_an_audio_that_changes_between_episodes_lists_both_and_marks_custom(monkeypatch):
    """El caso de Arcane: 5 capítulos con Atmos en inglés y 5 sin él. Anunciar
    solo el Atmos mentiría sobre la mitad del pack, así que salen los dos y el
    nombre avisa con CUSTOM."""
    texto, custom = _audios(monkeypatch, [
        {"ENG": "DD+ Atmos 5.1", "ESP": "DD+ 5.1", "JPN": "DD+ 5.1"},
        {"ENG": "DD+ 5.1", "ESP": "DD+ 5.1", "JPN": "DD+ 5.1"},
    ])
    assert custom is True
    assert texto == "ENG DD+ Atmos 5.1 ENG-ESP-JPN DD+ 5.1"


def test_an_audio_missing_from_some_episodes_also_marks_custom(monkeypatch):
    """Un idioma que solo está en algunos capítulos es el mismo problema:
    falta en los demás."""
    texto, custom = _audios(monkeypatch, [
        {"ESP": "DD+ 5.1", "JPN": "FLAC 2.0"},
        {"ESP": "DD+ 5.1"},
    ])
    assert custom is True
    assert "JPN" in texto and "ESP" in texto


def test_the_same_codec_with_different_channels_is_a_different_track(monkeypatch):
    """5.1 en unos capítulos y 2.0 en otros no es la misma pista: quien baja el
    pack no recibe 5.1 en todos."""
    _texto, custom = _audios(monkeypatch, [
        {"ESP": "DD+ 5.1"}, {"ESP": "DD+ 2.0"},
    ])
    assert custom is True


def test_dual_survives_when_the_pack_really_is_dual(monkeypatch):
    """DUAL/MULTI siguen valiendo cuando NO hay CUSTOM: ahí sí es verdad que
    todos los capítulos traen esos idiomas."""
    texto, custom = _audios(monkeypatch, [
        {"ESP": "DD 5.1", "ENG": "DD 5.1"}, {"ESP": "DD 5.1", "ENG": "DD 5.1"},
    ])
    assert custom is False and texto == "DUAL DD 5.1"


def test_a_worse_track_of_a_language_every_episode_has_is_not_named(monkeypatch):
    """Dentro de un capítulo ya se elige la mejor pista de cada idioma (eso lo
    hace media_info_service). Si TODOS la traen, nombrar la mejor no miente y
    el pack no es CUSTOM."""
    texto, custom = _audios(monkeypatch, [
        {"ESP": "TrueHD 5.1"}, {"ESP": "TrueHD 5.1"},
    ])
    assert custom is False and texto == "ESP TrueHD 5.1"


# --- El progreso mientras se genera la nomenclatura ------------------------

def test_the_progress_names_the_episode_being_worked_on(isolated_db, tmp_path, monkeypatch):
    """La barra publicaba el progreso DESPUÉS de cada capítulo, así que durante
    todo el primero (el más lento: es el que paga la consulta del título a
    TMDb) se quedaba en "0 de N" y sin ningún nombre, y a partir de ahí
    enseñaba el capítulo YA TERMINADO mientras trabajaba en el siguiente."""
    from emuwarez_uploadrr.services import season_pack as sp

    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece" / "Season 1"
    folder.mkdir(parents=True)
    for i in (1, 2, 3):
        f = folder / f"S01E0{i}.mkv"
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages="spa", subtitle_languages="spa", source="WEB-DL")

    visto = []
    real = sp.build_nomenclature_proposal

    def espia(item_id, **kw):
        # Lo que vería el asistente justo mientras se trabaja este capítulo.
        visto.append(dict(sp.get_season_plan_progress(season_id)))
        return real(item_id, **kw)

    monkeypatch.setattr(sp, "build_nomenclature_proposal", espia)
    sp.build_season_pack_plan(season_id, conn=conn)

    assert [p["done"] for p in visto] == [0, 1, 2], visto
    # Y el nombre es el del capítulo EN CURSO, no el del anterior.
    assert [p["current_title"] for p in visto] == [
        "One Piece S01E01", "One Piece S01E02", "One Piece S01E03",
    ], visto
    # Al acabar, la cuenta cuadra con el total.
    final = sp.get_season_plan_progress(season_id)
    assert final["done"] == final["total"] == 3
    conn.close()


# ---------------------------------------------------------------------------
# Un solo proveedor para el pack y sus capítulos
# ---------------------------------------------------------------------------

def _renombrar_capitulo(conn, tmp_path, numero, nombre):
    viejo = tmp_path / "One Piece" / "Season 1" / f"S01E0{numero}.mkv"
    nuevo = viejo.with_name(nombre)
    viejo.rename(nuevo)
    conn.execute("UPDATE library_items SET path = ? WHERE path = ?", (str(nuevo), str(viejo)))
    conn.commit()


def test_el_proveedor_sugerido_para_el_pack_llega_a_todos_los_capitulos(isolated_db, tmp_path, monkeypatch):
    """El fallo real: la carpeta salía "... FLMN WEB-DL ..." (sugerido por TMDb) y
    los capítulos sin FLMN, porque cada uno decidía su proveedor por separado."""
    from emuwarez_uploadrr.services import source_assistant
    monkeypatch.setattr(source_assistant, "suggest_provider_for_item",
                        lambda item_id, conn=None: {"suggested": "FLMN", "tmdb_providers": ["FLMN"]})
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_de_dos(conn, tmp_path), conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert "FLMN WEB-DL" in plan["season_pack_title"]
    assert all("FLMN.WEB-DL" in e["nombre"] for e in plan["episodes"]), [e["nombre"] for e in plan["episodes"]]
    assert plan["provider"] == "FLMN"
    assert plan["provider_source"] == "tmdb"
    assert "TMDb" in plan["provider_source_detail"]
    conn.close()


def test_el_proveedor_de_un_capitulo_se_aplica_a_todo_el_pack(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path)
    _renombrar_capitulo(conn, tmp_path, 1, "S01E01.FLMN.WEB-DL.mkv")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert "FLMN WEB-DL" in plan["season_pack_title"]
    assert all("FLMN.WEB-DL" in e["nombre"] for e in plan["episodes"]), [e["nombre"] for e in plan["episodes"]]
    assert plan["provider_source"] == "file"
    assert plan["provider_source_detail"] == (
        "detectado en el nombre del archivo del capítulo 1; lo traen 1 de 2 capítulos y se aplica a todos")
    conn.close()


def test_el_proveedor_impuesto_por_el_pack_no_se_guarda_en_el_capitulo(isolated_db, tmp_path):
    """Es una decisión del pack: la propuesta guardada del capítulo 2 no cambia."""
    from emuwarez_uploadrr.services.nomenclature import get_latest_nomenclature_proposal
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path)
    _renombrar_capitulo(conn, tmp_path, 1, "S01E01.FLMN.WEB-DL.mkv")
    build_season_pack_plan(season_id, conn=conn)
    ep2 = conn.execute("SELECT id FROM library_items WHERE episode_number = 2").fetchone()[0]
    guardada = get_latest_nomenclature_proposal(ep2, conn=conn)
    assert guardada is None or not guardada.get("provider_final")
    conn.close()


def test_el_proveedor_elegido_a_mano_para_el_pack_no_se_guarda_en_los_capitulos(isolated_db, tmp_path):
    """Con NF elegido a mano para el pack, las propuestas guardadas de los capítulos no lo llevan."""
    from emuwarez_uploadrr.services.nomenclature import get_latest_nomenclature_proposal
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path)
    plan = build_season_pack_plan(season_id, conn=conn, provider_override="NF")
    assert plan["provider"] == "NF"
    for (ep,) in conn.execute("SELECT id FROM library_items WHERE episode_number IN (1, 2)").fetchall():
        guardada = get_latest_nomenclature_proposal(ep, conn=conn)
        assert guardada is None or guardada.get("provider_final") != "NF"
    conn.close()


def test_sin_proveedor_elegido_para_el_pack_no_caduca_la_propuesta_del_capitulo(isolated_db, tmp_path):
    """«Sin proveedor» también es una decisión del pack: la propuesta guardada del capítulo 1 sigue."""
    from emuwarez_uploadrr.services.nomenclature import get_latest_nomenclature_proposal
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path)
    _renombrar_capitulo(conn, tmp_path, 1, "S01E01.FLMN.WEB-DL.mkv")
    build_season_pack_plan(season_id, conn=conn)
    ep1 = conn.execute("SELECT id FROM library_items WHERE episode_number = 1").fetchone()[0]
    antes = get_latest_nomenclature_proposal(ep1, conn=conn)
    plan = build_season_pack_plan(season_id, conn=conn, provider_override="")
    assert plan["provider"] is None
    despues = get_latest_nomenclature_proposal(ep1, conn=conn)
    assert (antes or {}).get("id") == (despues or {}).get("id")
    conn.close()


def test_un_proveedor_solo_en_la_carpeta_no_se_aplica(isolated_db, tmp_path):
    """Coincidencia débil: "FLMN" solo en una carpeta de la ruta, no en el nombre
    de ningún archivo. Ni el pack ni los capítulos lo llevan; se avisa."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece FLMN" / "Season 1"
    folder.mkdir(parents=True)
    for i in (1, 2):
        f = folder / f"S01E0{i}.WEB-DL.mkv"
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages="spa", source="WEB-DL")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert plan["provider"] is None
    assert plan["provider_source"] is None
    assert "FLMN" not in plan["season_pack_title"]
    assert not any("FLMN" in e["nombre"] for e in plan["episodes"])
    assert any("FLMN solo aparece en una carpeta" in w for w in plan["warnings"]), plan["warnings"]
    conn.close()


def test_el_proveedor_elegido_a_mano_dice_que_es_manual(isolated_db, tmp_path):
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_de_dos(conn, tmp_path), conn=conn, provider_override="NF")
    assert plan["provider"] == "NF"
    assert plan["provider_source"] == "manual"
    assert all("NF.WEB-DL" in e["nombre"] for e in plan["episodes"])
    conn.close()


def _pack_con_proveedores_distintos(conn, tmp_path):
    season_id = _pack_de_dos(conn, tmp_path)
    _renombrar_capitulo(conn, tmp_path, 1, "S01E01.AMZN.WEB-DL.mkv")
    _renombrar_capitulo(conn, tmp_path, 2, "S01E02.NF.WEB-DL.mkv")
    return season_id


def test_proveedores_distintos_dicen_cuales_para_elegir_uno(isolated_db, tmp_path):
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_con_proveedores_distintos(conn, tmp_path), conn=conn)
    assert plan["status"] == "blocked"
    assert plan["provider_conflict"] == ["AMZN", "NF"]
    conn.close()


def test_elegir_proveedor_desbloquea_un_pack_con_proveedores_distintos(isolated_db, tmp_path):
    """El error pide "elige uno en Proveedor": elegirlo tiene que bastar."""
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_con_proveedores_distintos(conn, tmp_path), conn=conn,
                                  provider_override="NF")
    assert plan["status"] == "valid", plan["errors"]
    assert plan["provider_conflict"] == []
    assert "NF WEB-DL" in plan["season_pack_title"]
    assert all("NF.WEB-DL" in e["nombre"] and "AMZN" not in e["nombre"] for e in plan["episodes"])
    conn.close()


def test_el_aviso_de_la_carpeta_sale_aunque_otro_capitulo_traiga_proveedor(isolated_db, tmp_path):
    """E01 trae AMZN en el nombre y E02 solo encuentra NF en la carpeta: se avisa de NF."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece NF" / "Season 1"
    folder.mkdir(parents=True)
    for i, nombre in ((1, "S01E01.AMZN.WEB-DL.mkv"), (2, "S01E02.WEB-DL.mkv")):
        f = folder / nombre
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages="spa", source="WEB-DL")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["provider"] == "AMZN"
    assert any("NF solo aparece en una carpeta" in w for w in plan["warnings"]), plan["warnings"]
    conn.close()


def test_el_aviso_de_la_carpeta_no_niega_el_proveedor_que_otro_capitulo_trae(isolated_db, tmp_path):
    """E01 trae AMZN en el nombre y E02 solo lo encuentra en la carpeta: el pack
    lleva AMZN y el aviso habla del capítulo 2 sin decir que no se aplica."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece AMZN" / "Season 1"
    folder.mkdir(parents=True)
    for i, nombre in ((1, "S01E01.AMZN.WEB-DL.mkv"), (2, "S01E02.WEB-DL.mkv")):
        f = folder / nombre
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages="spa", source="WEB-DL")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["provider"] == "AMZN"
    assert plan["warnings"] == [
        "En el capítulo 2, el proveedor AMZN solo aparece en una carpeta de la ruta, no en el nombre "
        "del archivo: esa coincidencia no cuenta. El pack lleva AMZN igualmente porque otro capítulo "
        "lo trae en el nombre."
    ]
    assert all("AMZN.WEB-DL" in e["nombre"] for e in plan["episodes"])
    conn.close()


def test_sin_proveedor_elegido_a_mano_quita_el_del_nombre(isolated_db, tmp_path):
    """"" es "Sin proveedor" elegido a mano, distinto de no elegir (None): ni el
    pack ni los capítulos llevan el AMZN que trae el nombre."""
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path)
    _renombrar_capitulo(conn, tmp_path, 1, "S01E01.AMZN.WEB-DL.mkv")
    _renombrar_capitulo(conn, tmp_path, 2, "S01E02.AMZN.WEB-DL.mkv")
    plan = build_season_pack_plan(season_id, conn=conn, provider_override="")
    assert plan["status"] == "valid", plan["errors"]
    assert plan["provider"] is None
    assert plan["provider_source"] == "manual"
    assert "AMZN" not in plan["season_pack_title"]
    assert not any("AMZN" in e["nombre"] for e in plan["episodes"]), [e["nombre"] for e in plan["episodes"]]
    # Sin elegir nada, el del nombre sigue valiendo.
    assert build_season_pack_plan(season_id, conn=conn)["provider"] == "AMZN"
    conn.close()


def test_sin_proveedor_elegido_a_mano_desbloquea_proveedores_distintos(isolated_db, tmp_path):
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_con_proveedores_distintos(conn, tmp_path), conn=conn,
                                  provider_override="")
    assert plan["status"] == "valid", plan["errors"]
    assert not any("AMZN" in e["nombre"] or "NF." in e["nombre"] for e in plan["episodes"])
    conn.close()


def test_las_comprobaciones_usan_el_proveedor_elegido(isolated_db, tmp_path):
    """Con proveedores distintos, las comprobaciones bloqueaban aunque el
    usuario ya hubiera elegido uno: no recibían su elección."""
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    conn = _open(isolated_db)
    season_id = _pack_con_proveedores_distintos(conn, tmp_path)

    def pack(**kw):
        checks = run_upload_checks(conn, season_id, scope="content", **kw)["checks"]
        return next(c for c in checks if c["id"] == "season_pack")

    assert pack()["status"] == "fail"
    assert pack(provider_override="NF")["status"] == "ok", pack(provider_override="NF")
    conn.close()


def test_las_comprobaciones_de_un_pack_listo_dan_el_nombre_del_torrent(isolated_db, tmp_path):
    """«Subir por lotes» enseña el nombre de cada pack sin abrir el asistente: sale
    del plan que las comprobaciones ya calculan. Un pack bloqueado no lo da."""
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    conn = _open(isolated_db)
    season_id = _pack_con_proveedores_distintos(conn, tmp_path)

    assert run_upload_checks(conn, season_id, scope="content")["nombre"] is None
    listo = run_upload_checks(conn, season_id, scope="content", provider_override="NF")
    plan = build_season_pack_plan(season_id, conn=conn, provider_override="NF")
    assert listo["nombre"] == plan["season_pack_title"]
    assert "NF" in listo["nombre"]
    # Y los avisos del plan, que el lote enseña por temporada (el asistente los deja corregir).
    esperados = [*plan["warnings"], *(w for w in (plan.get("source_mismatch_warning"), plan.get("audio_warning")) if w)]
    assert listo["avisos"] == esperados
    assert listo["sin_idioma"] is bool(plan.get("audio_warning"))
    conn.close()


def test_las_comprobaciones_de_un_pack_dicen_si_tiene_audio_sin_idioma(isolated_db, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import image_hosts, integration_tests, season_pack, upload_checks
    # El ámbito «environment» no debe salir a la red aunque haya carpeta de Uploadrr.
    monkeypatch.setattr(image_hosts, "test_image_host", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(integration_tests, "test_emuwarez_connection", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(integration_tests, "test_qbit_connection", lambda *a, **k: {"ok": True})
    conn = _open(isolated_db)
    season_id = _pack_con_proveedores_distintos(conn, tmp_path)
    plan = build_season_pack_plan(season_id, conn=conn, provider_override="NF")
    plan["audio_warning"] = "La pista 2 no tiene idioma."
    monkeypatch.setattr(season_pack, "build_season_pack_plan", lambda *a, **k: plan)

    r = upload_checks.run_upload_checks(conn, season_id, scope="content")

    assert r["sin_idioma"] is True
    assert r["avisos"][-1] == "La pista 2 no tiene idioma."
    assert upload_checks.run_upload_checks(conn, season_id, scope="environment")["avisos"] == []
    conn.close()


def test_con_proveedores_distintos_el_aviso_no_dice_que_el_pack_lo_lleva(isolated_db, tmp_path):
    """E01 AMZN y E03 NF en el nombre, E02 AMZN solo en la carpeta: el plan se
    bloquea, así que el aviso no puede decir que el pack lleva AMZN."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    folder = tmp_path / "One Piece AMZN" / "Season 1"
    folder.mkdir(parents=True)
    for i, nombre in ((1, "S01E01.AMZN.WEB-DL.mkv"), (2, "S01E02.WEB-DL.mkv"), (3, "S01E03.NF.WEB-DL.mkv")):
        f = folder / nombre
        f.write_bytes(b"video")
        _seed_episode(conn, season_id, number=i, title=f"One Piece S01E0{i}", path=str(f),
                      quality="WEBDL-1080p", video_codec="x264", audio_codec="AC3",
                      audio_languages="spa", source="WEB-DL")
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "blocked"
    assert plan["warnings"] == [
        "En el capítulo 2, el proveedor AMZN solo aparece en una carpeta de la ruta, no en el nombre "
        "del archivo: esa coincidencia no cuenta."
    ]
    conn.close()


def test_un_pack_sin_castellano_da_una_linea_por_motivo_y_no_una_por_capitulo():
    from emuwarez_uploadrr.services.season_pack import _spanish_errors
    caps = [{"episode": {"episode_number": n, "audio_languages": "cat/jpn", "subtitle_languages": "cat"}}
            for n in range(1, 29)]
    caps.append({"episode": {"episode_number": 30, "audio_languages": "eng", "subtitle_languages": ""}})
    assert _spanish_errors(caps) == [
        "Los capítulos 1-28 no tienen castellano ni en el audio (cat/jpn) ni en los subtítulos (cat).",
        "El capítulo 30 no tiene castellano ni en el audio (eng) ni en los subtítulos (sin subtítulos detectados).",
    ]
    otros = _spanish_errors(caps, "nobs")
    assert len(otros) == 2 and otros[0].startswith("Capítulos 1-28: N.O.B.S no lo admite")
    assert otros[1].startswith("Capítulo 30: N.O.B.S no lo admite")


def test_numeros_de_capitulo_juntan_las_tiradas_de_tres_o_mas():
    from emuwarez_uploadrr.services.season_pack import _numeros
    assert _numeros([1, 2]) == "1, 2"
    assert _numeros([2, 4, 6, 7, 8, 9]) == "2, 4, 6-9"
    assert _numeros([1, 2, None, 3]) == "1, 2, None, 3"


def _by_hand(conn, episode_id, **campos):
    from emuwarez_uploadrr.services.nomenclature import save_manual_nomenclature_fields
    fields = {"title": "One Piece", "season_episode": "S01E01", "year": 1999, "resolution": "1080p",
              "source": "WEB-DL", "dynamic_range": "HDR", "video_codec": "x264", "audio_summary": "ESP DD",
              "subs": "SUBS", "tag": "GRUPO", **campos}
    save_manual_nomenclature_fields(episode_id, fields, {"torrent_name": "x", "internal_mkv_title": "x"}, conn=conn)


def test_hand_edited_episode_keeps_the_pack_hdr(isolated_db, tmp_path):
    """An episode uploaded on its own before has a hand-edited proposal: its HDR still counts."""
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path, dynamic_range=["HDR10", "HDR10"])
    ep1 = build_season_pack_plan(season_id, conn=conn)["episodes"][0]["episode_id"]
    _by_hand(conn, ep1)
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert plan["dynamic_range"] == "HDR"

    # One saved before it kept raw_json: the HDR is among its fields. Clearing raw_json leaves the plan's fingerprint
    # as it was, so the cached plan is dropped by hand.
    from emuwarez_uploadrr.services.season_pack import olvidar_planes
    conn.execute("UPDATE nomenclature_proposals SET raw_json = NULL WHERE library_item_id = ?", (ep1,))
    conn.commit()
    olvidar_planes()
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert plan["dynamic_range"] == "HDR"


def test_hand_edited_resolution_matches_the_automatic_one(isolated_db, tmp_path):
    """«2160p 4K UHD» (hand-edited) and «2160p» (automatic) are the same resolution: no warning."""
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path, resolution=["2160p", "2160p"])
    ep1 = build_season_pack_plan(season_id, conn=conn)["episodes"][0]["episode_id"]
    _by_hand(conn, ep1, resolution="2160p 4K UHD", dynamic_range=None)
    plan = build_season_pack_plan(season_id, conn=conn)
    assert not any("resolución" in w for w in plan["warnings"]), plan["warnings"]
    assert plan["resolution"] == "2160p"
    assert " 2160p 4K UHD " in plan["season_pack_title"]


def test_without_mediainfo_episode_audio_uses_tracker_tokens():
    """«EAC3» with 6 channels is «DD+ 5.1», as MediaInfo says it; raw, the pack was marked CUSTOM for nothing."""
    from emuwarez_uploadrr.services.season_pack import _episode_audio_by_language
    ep = {"path": None, "audio_codec": "EAC3", "audio_channels": "6", "audio_languages": "spa / eng"}
    assert _episode_audio_by_language(ep, None) == {"ESP": "DD+ 5.1", "ENG": "DD+ 5.1"}
    # Channels without a codec are not a track: "5.1" alone would be named as if it were the codec.
    assert _episode_audio_by_language({**ep, "audio_codec": None}, None) == {"ESP": "", "ENG": ""}


def test_a_codec_with_unknown_channels_keeps_its_whole_name(monkeypatch):
    """«DTS-HD MA» with no channels was split as codec «DTS-HD» + channels «MA», and the pack said «DTS»."""
    texto, custom = _audios(monkeypatch, [{"ESP": "DTS-HD MA"}, {"ESP": "DTS-HD MA"}])
    assert custom is False
    assert texto == "ESP DTS-HD MA"
    texto, _ = _audios(monkeypatch, [{"ESP": "DTS-HD MA 5.1"}, {"ESP": "DTS-HD MA 5.1"}])
    assert texto == "ESP DTS-HD MA 5.1"


def test_un_fichero_con_dos_capitulos_bloquea_el_pack(isolated_db, tmp_path):
    """Sonarr gives a multi-episode file (S01E02E03) to two episode rows with the same path. Linked once it would be
    named S01E02 alone (no E03), twice it would upload one file as two episodes: the plan is blocked, saying why."""
    conn = _open(isolated_db)
    _series_id, season_id = _seed_series_season(conn)
    uno = tmp_path / "S01E01.mkv"
    uno.write_bytes(b"video")
    doble = tmp_path / "S01E02E03.mkv"
    doble.write_bytes(b"video")
    _seed_episode(conn, season_id, number=1, title="One Piece S01E01", path=str(uno), quality="WEBDL-1080p")
    _seed_episode(conn, season_id, number=2, title="One Piece S01E02", path=str(doble), quality="WEBDL-1080p")
    _seed_episode(conn, season_id, number=3, title="One Piece S01E03", path=str(doble), quality="WEBDL-1080p")

    plan = build_season_pack_plan(season_id, conn=conn)

    assert plan["status"] == "blocked"
    assert plan["episodes"] == []
    assert any("Los capítulos 2, 3 comparten fichero" in e for e in plan["errors"])
    conn.close()


@pytest.mark.parametrize("subs, detalle", [
    (["spa", None], "ESP (1), sin subtítulos (2)"),
    (["spa / eng", "spa"], "ESP-ENG (1), ESP (2)"),  # both names say SUBS: only the languages tell them apart
])
def test_a_pack_whose_episodes_have_different_subtitles_warns(isolated_db, tmp_path, subs, detalle):
    conn = _open(isolated_db)
    plan = build_season_pack_plan(_pack_de_dos(conn, tmp_path, subtitle_languages=subs), conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert (f"Los capítulos no llevan todos los mismos subtítulos: {detalle}. Revisa que no falten en ninguno."
            in plan["warnings"]), plan["warnings"]
    conn.close()


def test_the_subtitles_compared_are_the_file_s_and_an_unknown_episode_is_left_out(monkeypatch):
    from emuwarez_uploadrr.services import media_info_service, season_pack
    leidos = {"a": {"audio_languages": "ESP", "subtitle_languages": "ENG / ESP"},
              "b": {"audio_languages": "ESP", "subtitle_languages": "ESP"}}
    monkeypatch.setattr(media_info_service, "read_media_info_summary", leidos.get)

    def aviso(*rutas):
        return season_pack._aviso_subtitulos([
            {"episode": {"episode_number": n, "path": r}, "proposal": {}} for n, r in enumerate(rutas, 1)])
    assert "ESP-ENG (1), ESP (2)" in aviso("a", "b")
    assert aviso("a", "a", "unread") is None


def test_a_pack_whose_episodes_are_from_different_groups_warns(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path, release_group=["GRUPO", "OTRO"])
    plan = build_season_pack_plan(season_id, conn=conn)
    assert plan["status"] == "valid", plan["errors"]
    assert ("Los capítulos no son todos del mismo grupo: GRUPO (1), OTRO (2). El pack va con el Tag GRUPO."
            in plan["warnings"]), plan["warnings"]
    assert [e["release_group"] for e in plan["episodes"]] == ["GRUPO", "OTRO"]
    sin_tag = build_season_pack_plan(season_id, conn=conn, tag_override="")
    assert "Los capítulos no son todos del mismo grupo: GRUPO (1), OTRO (2). El pack va sin Tag." in sin_tag["warnings"]
    conn.close()


def test_the_same_group_in_other_case_or_matching_subtitles_say_nothing(isolated_db, tmp_path):
    conn = _open(isolated_db)
    season_id = _pack_de_dos(conn, tmp_path, release_group=["GRUPO", "grupo"], subtitle_languages=["spa / eng", "eng / spa"])
    plan = build_season_pack_plan(season_id, conn=conn)
    assert not any("grupo" in w or "subtítulos" in w for w in plan["warnings"]), plan["warnings"]
    conn.close()
