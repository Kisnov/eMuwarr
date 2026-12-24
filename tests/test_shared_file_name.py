"""The uploads folder's file, one for every tracker: the release's own name, or one made in English."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from emuwarez_uploadrr.integrations.radarr import movie_to_library_item
from emuwarez_uploadrr.integrations.sonarr import episode_to_library_item
from emuwarez_uploadrr.release_names import arr_release_name, as_release_name, pack_release_name
from emuwarez_uploadrr.services import shared_file_name as sfn
from emuwarez_uploadrr.services import upload_queue as uq
from tests.test_subida_sin_tocar_semillas import (  # noqa: F401 (fixtures)
    FICHERO, PROPUESTO, _modo, _pelicula, _subir, _temporada, entorno, herramientas, mkv_base,
    _borrar,
)

RELEASE = "Movie.2024.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO"


@pytest.fixture
def conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    yield c
    c.close()


@pytest.mark.parametrize("name, expected", [
    (RELEASE, RELEASE),
    (f"{RELEASE}.mkv", RELEASE),
    (f"/downloads/{RELEASE}/{RELEASE}.mkv", RELEASE),
    (f"D:\\downloads\\{RELEASE}.mkv", RELEASE),
    ("Movie 2024 BluRay 1080p DTS-HD MA 5.1 x264-GRUPO", "Movie 2024 BluRay 1080p DTS-HD MA 5.1 x264-GRUPO"),
    # The library's own names, with an id or the quality as Radarr/Sonarr write it.
    ("Movie (2024) {tmdb-603} [Bluray-1080p]", None),
    ("Movie (2024) [tmdbid-603] 1080p BluRay", None),
    ("Movie (2024) tt0133093 1080p WEB-DL", None),
    ("Movie (2024) WEBDL-1080p", None),
    # Not a release's: no quality, or nothing but it (an obfuscated download).
    ("Movie (2024)", None), ("1080p", None), ("a8f3c1d9e", None), ("", None), (None, None), (7, None),
    # A library that writes the quality like a release, or a word of the title that is also one.
    ("Movie (2024) Bluray 1080p", None), ("Movie (2024) [WEB-DL][1080p]", None), ("Charlotte's Web (2006)", None),
    ("The.Web.S01E01-GRUPO", None), ("Movie (2024) {edition-Extended} 1080p x264-GRUPO", None),
    ("Show.S01E01.WEB.x264-GRUPO", "Show.S01E01.WEB.x264-GRUPO"),
    ("[Grupo] Show - 01v2 (1080p) [ABCD1234]", "[Grupo] Show - 01v2 (1080p) [ABCD1234]"),
    ("Show.2024.12.23.1080p.WEB.h264-GRUPO", "Show.2024.12.23.1080p.WEB.h264-GRUPO"),
    ("Movie: 2024 1080p WEB-DL-GRUPO", None), ("M" * 236 + ".1080p", None),
])
def test_only_a_name_that_reads_as_a_release_counts(name, expected):
    assert as_release_name(name) == expected


@pytest.mark.parametrize("entry, expected", [
    ({"originalFilePath": f"Folder/{RELEASE}.mkv", "sceneName": "Other.2024.720p.WEB-DL-GRUPO"}, RELEASE),
    ({"originalFilePath": "abc123.mkv", "sceneName": RELEASE}, RELEASE),
    ({"sceneName": ""}, None), ({}, None), (None, None),
])
def test_radarr_and_sonarr_release_name(entry, expected):
    assert arr_release_name(entry) == ({"releaseName": expected} if expected else {})


def test_the_sync_keeps_the_release_name():
    movie = {"id": 1, "title": "Movie", "movieFile": {"id": 2, "path": "/m/Movie {tmdb-1}.mkv", "sceneName": RELEASE}}
    item = movie_to_library_item(movie, instance_id=1, instance_name="Arr")
    assert json.loads(item.raw_json)["releaseName"] == RELEASE
    name = "Show.S01E01.1080p.WEB-DL-GRUPO"
    episode = episode_to_library_item({"id": 1, "seasonNumber": 1, "episodeNumber": 1, "title": "One", "hasFile": True},
                                      {"id": 3, "path": "/s/Show - S01E01.mkv", "sceneName": name},
                                      {"id": 7, "title": "Show"}, instance_id=1, instance_name="Arr")
    assert json.loads(episode.raw_json)["releaseName"] == name


@pytest.mark.parametrize("names, expected", [
    (["Show.S01E01.Pilot.1080p.WEB-DL-GRUPO", "Show.S01E02.Second.One.1080p.WEB-DL-GRUPO"], "Show.S01.1080p.WEB-DL-GRUPO"),
    (["Show S01E01 1080p WEB-DL-GRUPO", "Show S01E02 1080p WEB-DL-GRUPO"], "Show S01 1080p WEB-DL-GRUPO"),
    (["Show.S01E01.The.Part.1080p.NF.WEB-DL-GRUPO", "Show.S01E02.A.Part.1080p.NF.WEB-DL-GRUPO"],
     "Show.S01.1080p.NF.WEB-DL-GRUPO"),
    (["Show S01E01 One 1080p AMZN WEB-DL DDP5.1 H.264-GRUPO", "Show S01E02 1080p AMZN WEB-DL DDP5.1 H.264-GRUPO"],
     "Show S01 1080p AMZN WEB-DL DDP5.1 H.264-GRUPO"),
    (["Show.S01E01.A1080p.x264-GRUPO", "Show.S01E02.B1080p.x264-GRUPO"], None),
    (["Show.S01E01.1080p.WEB-DL-GRUPO", "Show.S01E02.1080p.WEB-DL-OTRO"], None),
    (["Show.S01E01.1080p.WEB-DL-GRUPO", "Other.S01E02.1080p.WEB-DL-GRUPO"], None),
    (["Show.S01E01.1080p.WEB-DL-GRUPO"], None),
])
def test_the_pack_is_named_after_what_its_episodes_share(names, expected):
    assert pack_release_name(names) == expected


@pytest.mark.parametrize("text, latin", [("1917", True), ("Amélie", True), ("まじっく快斗", False), ("Movie 快斗", False),
                                         ("Брат", False), ("", False), (None, False), ("?!", False)])
def test_latin(text, latin):
    assert sfn.is_latin(text) is latin


def _series(conn, **fields):
    row = {"item_type": "series", "title": "Magia", "tmdb_id": "9", "local_status": "Disponible", **fields}
    return dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (conn.execute(
        f"INSERT INTO library_items ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
        tuple(row.values())).lastrowid,)).fetchone())


def _tmdb(monkeypatch, english, alternatives=()):
    from emuwarez_uploadrr.integrations import tmdb
    from emuwarez_uploadrr.services import tmdb_titles
    monkeypatch.setattr(tmdb_titles, "resolve_english_title", lambda *a, **k: english)
    monkeypatch.setattr(tmdb_titles, "tmdb_configured", lambda *_a: True)
    monkeypatch.setattr(tmdb, "get_alternative_titles", lambda *a, **k: list(alternatives))


def test_the_title_is_never_in_japanese(conn, monkeypatch):
    _tmdb(monkeypatch, "まじっく快斗", ["快斗", "Magic Kaito"])
    japanese = {"title": "まじっく快斗", "original_title": "まじっく快斗"}
    # TMDb answers with the original title when there is no English one: the next that can be read counts.
    assert sfn.english_title(conn, _series(conn, **japanese, title_slug="magic-kaito-1412")) == "Magic Kaito 1412"
    assert sfn.english_title(conn, _series(conn, **japanese)) == "Magic Kaito"
    _tmdb(monkeypatch, "まじっく快斗")
    item = _series(conn, **japanese)
    assert sfn.english_title(conn, item) is None
    assert sfn.generated_name(conn, item, {"resolution": "1080p", "source": "WEB-DL"}) == "TMDb.9.1080p.WEB-DL"


def test_an_episode_is_named_in_english_after_its_series(conn, monkeypatch):
    _tmdb(monkeypatch, "Magic")
    series = _series(conn)
    season = _series(conn, item_type="season", title="Magia - Temporada 1", parent_id=series["id"], season_number=1)
    episode = _series(conn, item_type="episode", title="Uno", parent_id=season["id"], season_number=1, episode_number=2)
    fields = {"resolution": "1080p", "source": "WEB-DL", "provider_final": "CR", "video_codec": "AVC",
              "audio_summary": "ESP-JPN DD+ 5.1", "release_tag": "GRUPO"}
    assert sfn.generated_name(conn, episode, fields) == "Magic.S01E02.1080p.CR.WEB-DL.DDP5.1.H.264-GRUPO"
    assert sfn.generated_name(conn, season, fields, season_only=True) == "Magic.S01.1080p.CR.WEB-DL.DDP5.1.H.264-GRUPO"


def test_the_users_own_encode_gets_a_generated_name(conn, monkeypatch):
    from emuwarez_uploadrr.services import tracker_options
    _tmdb(monkeypatch, "Movie")
    monkeypatch.setattr(tracker_options, "personal_release_groups", lambda *_a: ["grupo"])
    item = _series(conn, item_type="movie", title="Peli", year=2024, release_group="GRUPO",
                   raw_json=json.dumps({"releaseName": RELEASE}))
    fields = {"resolution": "1080p", "source": "BluRay", "video_codec": "x265", "release_tag": "GRUPO"}
    assert sfn.file_name(conn, item, fields) == ("Movie.2024.1080p.BluRay.x265-GRUPO", sfn.GENERATED)
    assert sfn.file_name(conn, {**item, "release_group": "OTRO"}, fields) == (RELEASE, sfn.RELEASE)


def test_a_release_name_of_another_episode_is_not_used(conn, monkeypatch):
    _tmdb(monkeypatch, "Show")
    series = _series(conn)
    episodes = [_series(conn, item_type="episode", title=f"E{n}", parent_id=series["id"], season_number=1, episode_number=n,
                        raw_json=json.dumps({"releaseName": "Show.S01E01.1080p.WEB-DL-GRUPO"})) for n in (1, 2)]
    folder, names, origin = sfn.pack_names(conn, {**series, "item_type": "season", "season_number": 1},
                                           {"resolution": "1080p"}, [(e, {"resolution": "1080p"}) for e in episodes])
    assert names == {episodes[0]["id"]: "Show.S01E01.1080p.WEB-DL-GRUPO", episodes[1]["id"]: "Show.S01E02.1080p"}
    assert folder == "Show.S01.1080p" and origin == sfn.GENERATED


@pytest.mark.parametrize("name, used", [
    ("Show.S01E02.1080p.WEB-DL-GRUPO", True), ("Show.S01E01E02.1080p.WEB-DL-GRUPO", True),
    ("Show.2024.12.23.1080p.WEB-DL-GRUPO", True), ("[Grupo] Show - 02 (1080p)", True),
    ("Show.S01.1080p.WEB-DL-GRUPO", False), ("Show.S01E03.1080p.WEB-DL-GRUPO", False),
    ("Show.S02E02.1080p.WEB-DL-GRUPO", False),
])
def test_an_episode_does_not_take_the_name_of_its_season_or_of_another_one(conn, monkeypatch, name, used):
    _tmdb(monkeypatch, "Show")
    episode = _series(conn, item_type="episode", parent_id=_series(conn)["id"], season_number=1, episode_number=2,
                      raw_json=json.dumps({"releaseName": name}))
    assert sfn.file_name(conn, episode, {"resolution": "1080p"}) == (
        (name, sfn.RELEASE) if used else ("Show.S01E02.1080p", sfn.GENERATED))


def test_the_english_title_does_not_leave_the_database_locked(conn, monkeypatch):
    from emuwarez_uploadrr.services import tmdb_titles

    def resolve(c, *_a, **_k):
        c.execute("INSERT INTO app_state (key, value) VALUES ('cached', '1')")
        return "Movie"
    monkeypatch.setattr(tmdb_titles, "resolve_english_title", resolve)
    assert sfn.english_title(conn, _series(conn, item_type="movie")) == "Movie"
    assert not conn.in_transaction


# The whole queue, up to Uploadrr's start.

def _done(entorno, job):  # noqa: F811
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed', torrent_subido = 1 WHERE id = ?", (job["id"],))
    entorno["conn"].commit()


def _with_emuwarez_name(entorno, monkeypatch, item_id, proposal_id=None):  # noqa: F811
    """An upload from before: its file has eMuwarez's name."""
    with monkeypatch.context() as mp:
        mp.setattr(uq, "_uploads_folder_names", lambda _t, files: files)
        before = _subir(entorno, item_id, proposal_id)
    _done(entorno, before)
    return before


def test_another_tracker_shares_the_file_already_uploaded_with_its_old_name(entorno, mkv_base, monkeypatch):  # noqa: F811
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    before = _with_emuwarez_name(entorno, monkeypatch, movie["id"], movie["proposal_id"])

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")

    mine = entorno["uploads"] / "NOBS" / f"{PROPUESTO}.mkv"
    assert r["visto"] == {"prepared_path": str(mine), "status": "ready"}, r["logs"]
    assert os.path.samefile(mine, before["visto"]["prepared_path"])
    assert any(m.startswith("Se conserva el nombre") for m in r["logs"])


def test_another_tracker_shares_a_pack_already_uploaded_with_its_old_names(entorno, mkv_base, monkeypatch):  # noqa: F811
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    pack = _temporada(entorno, mkv_base)
    before = _with_emuwarez_name(entorno, monkeypatch, pack["id"])
    inside = sorted(os.listdir(before["visto"]["prepared_path"]))

    r = _subir(entorno, pack["id"], tracker="nobs")

    theirs = Path(before["visto"]["prepared_path"])
    mine = entorno["uploads"] / "NOBS" / theirs.name
    assert r["visto"] == {"prepared_path": str(mine), "status": "ready"}, r["logs"]
    assert sorted(os.listdir(theirs)) == sorted(os.listdir(mine)) == inside
    assert all(os.path.samefile(theirs / n, mine / n) for n in inside)


def test_two_trackers_share_the_release_named_file(entorno, mkv_base):  # noqa: F811
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    _done(entorno, _subir(entorno, movie["id"], movie["proposal_id"]))

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")

    assert r["visto"]["status"] == "ready", r["logs"]
    emu, nobs = (entorno["uploads"] / d / f"{FICHERO}.mkv" for d in ("EMU", "NOBS"))
    assert r["visto"]["prepared_path"] == str(nobs) and os.path.samefile(emu, nobs)


def test_another_copy_with_the_same_name_does_not_take_the_first_ones_file(entorno, mkv_base):  # noqa: F811
    _modo(entorno, "ninguno")
    first = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    _done(entorno, _subir(entorno, first["id"], first["proposal_id"]))
    second = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media2" / "Peli (2024)", semilla=False)

    r = _subir(entorno, second["id"], second["proposal_id"])

    assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "EMU" / f"{PROPUESTO}.mkv"), "status": "ready"}, r["logs"]
    assert os.path.samefile(entorno["uploads"] / "EMU" / f"{FICHERO}.mkv", first["f"])


@pytest.mark.parametrize("held_by", ["nobody", "an adopted upload"])
def test_a_file_already_there_with_the_release_name_is_left_alone(entorno, mkv_base, held_by):  # noqa: F811
    """A cross-seed made by hand, or an upload made outside: the new one takes eMuwarez's name instead of failing."""
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    (entorno["uploads"] / "EMU").mkdir(parents=True)
    there = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    there.write_bytes(b"seeding")
    if held_by != "nobody":
        entorno["conn"].execute(
            "INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path, tracker, "
            "adoptada_qbit_hash, created_at, updated_at) VALUES (?, 'completed', 'completed', 'X', '', '', ?, 'nobs', "
            "'abc', 'x', 'x')", (movie["id"], str(there)))
        entorno["conn"].commit()

    r = _subir(entorno, movie["id"], movie["proposal_id"])

    assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "EMU" / f"{PROPUESTO}.mkv"), "status": "ready"}, r["logs"]
    assert there.read_bytes() == b"seeding"


@pytest.mark.parametrize("retitled", [True, False])
def test_a_retry_with_another_title_prepares_the_file_again(entorno, mkv_base, monkeypatch, retitled):  # noqa: F811
    """The internal title of the MKV is the torrent's: the file keeps its name, but not what was written in it."""
    from emuwarez_uploadrr.services import upload_folder
    from tests.test_subida_sin_tocar_semillas import _mkv_info, _reflink
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    conn = entorno["conn"]  # noqa: F811
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    conn.execute("UPDATE upload_jobs SET status = 'failed', etapa_parada = 'preflight' WHERE id = ?", (first["id"],))
    if retitled:
        conn.execute("UPDATE nomenclature_proposals SET proposed_filename = 'Otro-EMU', proposed_torrent_name = 'Otro-EMU'")
    conn.commit()

    r = _subir(entorno, movie["id"], movie["proposal_id"], retry_of_job_id=first["id"], reutiliza_preparacion=1)

    assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"), "status": "ready"}, r["logs"]
    assert any("el título ha cambiado" in m for m in r["logs"]) is retitled
    assert _mkv_info(entorno["uploads"] / "EMU" / f"{FICHERO}.mkv")["titulo"] == ("Otro-EMU" if retitled else PROPUESTO)


def test_a_retitled_retry_does_not_block_on_a_file_a_deleted_upload_may_seed(entorno, mkv_base):  # noqa: F811
    from emuwarez_uploadrr.services.settings import set_setting
    from tests.test_subida_sin_tocar_semillas import _borrar
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    emu = _subir(entorno, movie["id"], movie["proposal_id"])
    _done(entorno, emu)
    nobs = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")
    c = entorno["conn"]
    c.execute("UPDATE upload_jobs SET status = 'failed', etapa_parada = 'preflight' WHERE id = ?", (nobs["id"],))
    c.commit()
    _borrar(entorno, emu["id"])
    c.execute("UPDATE nomenclature_proposals SET proposed_filename = 'Otro-EMU', proposed_torrent_name = 'Otro-EMU'")
    c.commit()
    inode = (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").stat().st_ino

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs", retry_of_job_id=nobs["id"],
               reutiliza_preparacion=1)

    assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "NOBS" / f"{FICHERO}.mkv"), "status": "ready"}, r["logs"]
    assert (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").stat().st_ino == inode


@pytest.mark.parametrize("corrected", [True, False])
def test_a_corrected_track_does_not_reuse_the_file_without_it(entorno, mkv_base, monkeypatch, corrected):  # noqa: F811
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    _done(entorno, first)
    extra = {"remux_overrides_json": '{"1": {"language": "cat"}}'} if corrected else {}

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs", **extra)

    assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "NOBS" / f"{FICHERO}.mkv"), "status": "ready"}, r["logs"]
    reused = (f"Se reutiliza la preparación de la subida #{first['id']} (eMuwarez): «{FICHERO}.mkv» es el mismo fichero, "
              "así que el torrent tendrá las mismas piezas. Uploadrr reutilizará sus capturas y su torrent si siguen ahí.")
    assert (reused in r["logs"]) is not corrected


def test_a_retitled_retry_leaves_the_file_another_tracker_seeds(entorno, mkv_base):  # noqa: F811
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    _done(entorno, _subir(entorno, movie["id"], movie["proposal_id"]))
    nobs = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")
    c = entorno["conn"]
    c.execute("UPDATE upload_jobs SET status = 'failed', etapa_parada = 'preflight' WHERE id = ?", (nobs["id"],))
    c.execute("UPDATE nomenclature_proposals SET proposed_filename = 'Otro-EMU', proposed_torrent_name = 'Otro-EMU'")
    c.commit()

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs", retry_of_job_id=nobs["id"],
               reutiliza_preparacion=1)

    assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "NOBS" / f"{FICHERO}.mkv"), "status": "ready"}, r["logs"]
    assert (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").exists()


def test_an_upload_without_corrections_takes_the_file_without_them(entorno, mkv_base):  # noqa: F811
    from emuwarez_uploadrr.services.settings import set_setting
    for prefix in ("nobs", "mnv"):
        set_setting(entorno["conn"], f"{prefix}.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    _done(entorno, _subir(entorno, movie["id"], movie["proposal_id"]))
    _done(entorno, _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs",
                          remux_overrides_json='{"1": {"language": "cat"}}'))

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="mnv")

    assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "MNV" / f"{FICHERO}.mkv"), "status": "ready"}, r["logs"]


def test_the_prepared_file_is_shared_from_its_own_uploads_folder(entorno, mkv_base, monkeypatch):  # noqa: F811
    """Another file of that name in the main folder doesn't take its place."""
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    extra = entorno["tmp"] / "uploads_b"
    extra.mkdir()
    (extra / upload_folder.DISK_MARKER).touch()
    there = extra / f"{FICHERO}.mkv"
    os.rename(first["visto"]["prepared_path"], there)
    (entorno["uploads"] / f"{FICHERO}.mkv").write_bytes(b"other")
    entorno["conn"].execute("UPDATE upload_jobs SET prepared_path = ? WHERE id = ?", (str(there), first["id"]))
    _done(entorno, first)
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(extra)])
    monkeypatch.setattr(upload_folder, "ignored_extra_root", lambda _r: None)

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")

    mine = extra / "NOBS" / there.name
    assert r["visto"] == {"prepared_path": str(mine), "status": "ready"}, r["logs"]
    assert os.path.samefile(mine, there)


@pytest.mark.parametrize("marked", [True, False])
def test_a_retry_never_redoes_a_file_of_the_same_name_in_another_folder(entorno, mkv_base, monkeypatch, marked):  # noqa: F811
    """What the retried attempt left is in an extra folder; the main one has, by the same name, one nobody accounts for."""
    from emuwarez_uploadrr.services import upload_folder
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    extra = entorno["tmp"] / "uploads_b"
    (extra / "EMU").mkdir(parents=True)
    there = extra / "EMU" / f"{FICHERO}.mkv"
    os.rename(first["visto"]["prepared_path"], there)
    os.unlink(there)
    there.write_bytes(b"left by the failed attempt")
    seeding = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    seeding.write_bytes(b"seeding")
    entorno["conn"].execute("UPDATE upload_jobs SET prepared_path = ?, status = 'failed', etapa_parada = 'preflight' "
                            "WHERE id = ?", (str(there), first["id"]))
    entorno["conn"].commit()
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(extra)])
    monkeypatch.setattr(upload_folder, "ignored_extra_root", lambda _r: None)
    # Without its marker, an extra folder in use may be the bare directory under an unmounted disk.
    monkeypatch.setattr(upload_folder, "_used_before", lambda _r: True)
    if marked:
        (extra / upload_folder.DISK_MARKER).touch()

    r = _subir(entorno, movie["id"], movie["proposal_id"], retry_of_job_id=first["id"], reutiliza_preparacion=0)

    assert seeding.read_bytes() == b"seeding", r["logs"]
    if marked:
        assert r["visto"] == {"prepared_path": str(there), "status": "ready"}, r["logs"]
        assert there.read_bytes() != b"left by the failed attempt"  # redone in its own place
    else:
        assert there.read_bytes() == b"left by the failed attempt"
        assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "EMU" / "Peli.2024.1080p.WEB-DL.AVC.ESP-ENG-EMU.mkv"),
                              "status": "ready"}, r["logs"]


def test_a_retried_pack_never_redoes_a_folder_of_the_same_name_elsewhere(entorno, mkv_base, monkeypatch):  # noqa: F811
    from emuwarez_uploadrr.services import upload_folder
    _modo(entorno, "ninguno")
    pack = _temporada(entorno, mkv_base)
    first = _subir(entorno, pack["id"])
    extra = entorno["tmp"] / "uploads_b"
    extra.mkdir()
    (extra / upload_folder.DISK_MARKER).touch()
    by_hand = Path(first["visto"]["prepared_path"])
    there = extra / by_hand.name
    os.rename(by_hand, there)
    by_hand.mkdir()
    (by_hand / "seeding.mkv").write_bytes(b"seeding")
    entorno["conn"].execute("UPDATE upload_jobs SET prepared_path = ?, status = 'failed', etapa_parada = 'preflight' "
                            "WHERE id = ?", (str(there), first["id"]))
    entorno["conn"].commit()
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(extra)])
    monkeypatch.setattr(upload_folder, "ignored_extra_root", lambda _r: None)

    r = _subir(entorno, pack["id"], retry_of_job_id=first["id"], reutiliza_preparacion=0)

    assert r["visto"] == {"prepared_path": str(there), "status": "ready"}, r["logs"]
    assert [f.name for f in by_hand.iterdir()] == ["seeding.mkv"]


@pytest.mark.parametrize("spelling", ["/uploads/", "//uploads", "/./uploads"])
def test_a_retry_leaves_what_a_deleted_upload_seeds_however_the_folder_is_written(
        entorno, mkv_base, monkeypatch, spelling):  # noqa: F811
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.settings import set_setting
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", f"{entorno['tmp']}{spelling}")
    set_setting(entorno["conn"], "nobs.api_key", "c")
    _modo(entorno, "ninguno")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    emu = _subir(entorno, movie["id"], movie["proposal_id"])
    _done(entorno, emu)
    failed = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed', etapa_parada = 'preflight', tracker = 'emu', "
                            "prepared_path = ? WHERE id = ?", (emu["visto"]["prepared_path"], failed["id"]))
    entorno["conn"].commit()
    _borrar(entorno, emu["id"])
    seeding = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    os.unlink(seeding)
    seeding.write_bytes(b"seeding")

    _subir(entorno, movie["id"], movie["proposal_id"], retry_of_job_id=failed["id"], reutiliza_preparacion=0)

    assert seeding.read_bytes() == b"seeding"
    assert not (entorno["uploads"] / upload_folder.DISK_MARKER).exists()


def test_the_dynamic_range_is_the_proposals(conn, monkeypatch):
    _tmdb(monkeypatch, "Movie")
    item = _series(conn, item_type="movie", dynamic_range="HDR10")
    fields = {"resolution": "2160p", "source": "WEB-DL"}
    assert sfn.generated_name(conn, item, fields) == "Movie.2160p.WEB-DL.HDR"
    assert sfn.generated_name(conn, item, {**fields, "raw_json": '{"dynamic_range": "DV HDR10"}'}) == \
        "Movie.2160p.WEB-DL.DV.HDR"
    assert sfn.generated_name(conn, item, {**fields, "raw_json": '{"dynamic_range": null}'}) == "Movie.2160p.WEB-DL"
    assert sfn.generated_name(conn, item, {**fields, "raw_json": '{"x": 1}'}) == "Movie.2160p.WEB-DL.HDR"


@pytest.mark.parametrize("after, own", [(".1080p", True), ("-1080p", True), ("-720p", True), ("-576i", True),
                                        ("-4K", True), ("-10bit-1080p", True), ("-S01E03.1080p", False),
                                        ("-03.1080p", False), ("-E03.1080p", False), ("E03.1080p", False),
                                        (".E03.1080p", False), (" E03 1080p", False), ("_E03.1080p", False),
                                        (".S01E03.1080p", False), (".Extra.1080p", True)])
def test_a_dash_after_the_episode_is_a_separator_unless_another_one_follows(conn, monkeypatch, after, own):
    _tmdb(monkeypatch, "Other")
    season = _series(conn, item_type="season", season_number=1)
    name = f"Show-S01E02{after}-WEB-DL-x264-GRUPO"
    episode = _series(conn, item_type="episode", season_number=1, episode_number=2,
                      raw_json=json.dumps({"releaseName": name}))
    names = sfn.pack_names(conn, season, {}, [(episode, {})])[1]
    assert (names[episode["id"]] == name) is own


@pytest.mark.parametrize("says, expected", [({}, "HDR"), ({"dynamic_range": None}, None),
                                            ({"dynamic_range": "DV HDR10"}, "DV HDR")])
def test_a_packs_episodes_take_the_library_range_only_when_their_proposal_says_nothing(
        entorno, mkv_base, monkeypatch, says, expected):  # noqa: F811
    from emuwarez_uploadrr.services import season_pack
    from emuwarez_uploadrr.services.emu_format import format_hdr
    pack = _temporada(entorno, mkv_base)
    entorno["conn"].execute("UPDATE library_items SET dynamic_range = 'HDR10' WHERE item_type = 'episode'")
    entorno["conn"].commit()
    build = season_pack.build_nomenclature_proposal
    monkeypatch.setattr(season_pack, "build_nomenclature_proposal",
                        lambda *a, **k: {**build(*a, **k), "raw_json": json.dumps(says), "fields_json": None})
    plan = season_pack.build_season_pack_plan(pack["id"], conn=entorno["conn"])
    assert [format_hdr(ep["fields"]["dynamic_range"]) for ep in plan["episodes"]] == [expected, expected]


def test_a_pack_asks_for_its_title_once(conn, monkeypatch):
    calls = []
    monkeypatch.setattr(sfn, "english_title", lambda *_a: calls.append(1) or None)
    season = _series(conn, item_type="season", season_number=1)
    episodes = [(_series(conn, item_type="episode", season_number=1, episode_number=n), {}) for n in (1, 2, 3)]
    folder, names, _origin = sfn.pack_names(conn, season, {"resolution": "1080p"}, episodes)
    assert len(calls) == 1 and folder == "TMDb.9.S01.1080p" and list(names.values())[2] == "TMDb.9.S01E03"


def test_a_name_too_long_leaves_emuwarezs(entorno, mkv_base, monkeypatch):  # noqa: F811
    _modo(entorno, "ninguno")
    monkeypatch.setattr(sfn, "file_name", lambda *_a: ("M" * 252, sfn.GENERATED))
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    r = _subir(entorno, movie["id"], movie["proposal_id"])
    assert r["visto"]["prepared_path"] == str(entorno["uploads"] / "EMU" / f"{PROPUESTO}.mkv"), r["logs"]


def test_a_manual_folder_file_keeps_the_name_it_came_with():
    from emuwarez_uploadrr.services.library.carpeta import TIPO
    item = {"instance_type": TIPO, "path": f"/manual/{RELEASE}.mkv", "raw_json": "[]"}
    assert sfn.release_name(item) == RELEASE
    disc = {**item, "path": f"/manual/{RELEASE}/BDMV/STREAM/00001.m2ts"}
    assert sfn.release_name(disc) == RELEASE
    assert sfn.release_name({"path": item["path"], "raw_json": "[]"}) is None
    assert sfn.release_name({"raw_json": "{broken"}) is None


def test_alternative_titles_put_the_english_speaking_countries_first(conn, monkeypatch):
    from emuwarez_uploadrr.integrations import tmdb
    monkeypatch.setattr(tmdb, "request_json", lambda *a, **k: {"results": [
        {"iso_3166_1": "FR", "title": "Magie"}, {"iso_3166_1": "US", "title": " Magic "}, {"title": ""}, None]})
    assert tmdb.get_alternative_titles("tv", "9", api_key="k") == ["Magic", "Magie"]
