"""Path mappings: a Windows Radarr/Sonarr's paths, and MediaInfo reading the stored path mapped once, not twice."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import media_info_service, season_pack, source_assistant
from emuwarez_uploadrr.services.path_mapping import resolve_local_path
from emuwarez_uploadrr.services.settings import set_setting


# ---- Windows paths --------------------------------------------------------------------------------------------------

WINDOWS = [{"from": "D:\\Media", "to": "/mnt/media"}]


@pytest.mark.parametrize("arr_path, expected", [
    ("D:\\Media\\Movies\\F (2020)\\F.mkv", "/mnt/media/Movies/F (2020)/F.mkv"),
    ("d:\\Media\\Movies\\F.mkv", "/mnt/media/Movies/F.mkv"),
    ("D:/Media/Movies/F.mkv", "/mnt/media/Movies/F.mkv"),
    ("D:\\Media", "/mnt/media"),
    ("D:\\Media\\", "/mnt/media/"),
])
def test_path_mapping_windows_paths(arr_path, expected):
    assert resolve_local_path(arr_path, mappings=WINDOWS) == expected


def test_path_mapping_windows_prefix_must_be_a_whole_folder():
    assert resolve_local_path("D:\\MediaX\\F.mkv", mappings=WINDOWS) == "D:\\MediaX\\F.mkv"
    assert resolve_local_path("E:\\Media\\F.mkv", mappings=WINDOWS) == "E:\\Media\\F.mkv"


def test_path_mapping_windows_drive_root_and_unc_share():
    assert resolve_local_path("D:\\Media\\F.mkv", mappings=[{"from": "D:\\", "to": "/mnt/d"}]) == "/mnt/d/Media/F.mkv"
    assert resolve_local_path("\\\\nas\\pelis\\F.mkv",
                              mappings=[{"from": "\\\\nas\\pelis", "to": "/mnt/pelis"}]) == "/mnt/pelis/F.mkv"


def test_path_mapping_posix_unchanged():
    posix = [{"from": "/data/media", "to": "/mnt/emu"}]
    assert resolve_local_path("/data/media/movies/F.mkv", mappings=posix) == "/mnt/emu/movies/F.mkv"
    assert resolve_local_path("/data/media", mappings=posix) == "/mnt/emu"
    assert resolve_local_path("/Data/media/F.mkv", mappings=posix) == "/Data/media/F.mkv"
    assert resolve_local_path("/data/mediaX/F.mkv", mappings=posix) == "/data/mediaX/F.mkv"
    # A POSIX file name may hold a backslash: it isn't a separator there.
    assert resolve_local_path("/data/media/a\\b.mkv", mappings=posix) == "/mnt/emu/a\\b.mkv"


def test_path_mapping_posix_source_with_a_backslash_keeps_it_literal():
    """A POSIX `from` whose folder name holds a backslash is still POSIX: the rest of the path is not split on it."""
    posix = [{"from": "/data/a\\b", "to": "/mnt/media"}]
    assert resolve_local_path("/data/a\\b/c\\d.mkv", mappings=posix) == "/mnt/media/c\\d.mkv"
    assert resolve_local_path("/data/a/b/c.mkv", mappings=posix) == "/data/a/b/c.mkv"


@pytest.mark.parametrize("raw, expected", [
    ("D:\\Media\\Movies\\F (2020)\\F.mkv", "D:\\Media\\Movies\\F (2020)\\Nuevo.mkv"),
    ("\\\\nas\\pelis\\F.mkv", "\\\\nas\\pelis\\Nuevo.mkv"),
    ("D:/Media/F.mkv", "D:/Media/Nuevo.mkv"),
    ("/data/media/F (2020)/F.mkv", "/data/media/F (2020)/Nuevo.mkv"),
    ("/data/a\\b/F.mkv", "/data/a\\b/Nuevo.mkv"),
])
def test_path_mapping_rename_keeps_the_arr_folder(raw, expected):
    """After a rename in the uploads folder the stored path stays in Radarr/Sonarr's form, folder included."""
    from emuwarez_uploadrr.services.nomenclature import destino_arr
    assert destino_arr(raw, "Nuevo.mkv") == expected


# ---- MediaInfo gets the stored path (it maps it itself) ------------------------------------------------------------

_INFO = {"media": {"track": [
    {"@type": "General"},
    {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080"},
    {"@type": "Audio", "Format": "E-AC-3", "Channels": "6", "Language": "es"},
]}}


@pytest.fixture
def mapped_to_a_subfolder(isolated_db, monkeypatch):
    """`/…/data` mapped to `/…/data/nas`: mapping twice gives `/…/data/nas/nas/…`, which doesn't exist."""
    data = isolated_db / "data"
    real = data / "nas" / "movies" / "F.mkv"
    real.parent.mkdir(parents=True)
    real.write_bytes(b"video")
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "library.path_mappings", json.dumps([{"from": str(data), "to": str(data / "nas")}]))
    conn.commit()
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service.media_probe, "run_mediainfo_json", lambda path: _INFO)
    seen: list[str] = []
    real_report = media_info_service.build_mediainfo_report

    def spy(path, *args, **kwargs):
        seen.append(path)
        return real_report(path, *args, **kwargs)

    monkeypatch.setattr(media_info_service, "build_mediainfo_report", spy)
    yield conn, str(data / "movies" / "F.mkv"), seen
    conn.close()


def test_path_mapping_once_for_the_nomenclature_mediainfo(mapped_to_a_subfolder):
    from emuwarez_uploadrr.services.nomenclature import build_nomenclature_proposal
    conn, stored, seen = mapped_to_a_subfolder
    item_id = conn.execute(
        "INSERT INTO library_items (item_type, title, year, local_status, request_status, path) "
        "VALUES ('movie', 'F', 2020, 'Disponible', 'Sin petición', ?)", (stored,)).lastrowid
    conn.commit()
    proposal = build_nomenclature_proposal(item_id, conn=conn)
    assert seen == [stored]
    assert json.loads(proposal["raw_json"])["mediainfo_ok"] is True
    assert not any("Sin MediaInfo" in w for w in json.loads(proposal["warnings_json"]))


def test_path_mapping_once_for_a_pack_episode_audio(mapped_to_a_subfolder):
    conn, stored, seen = mapped_to_a_subfolder
    assert season_pack._episode_audio_by_language({"path": stored}, conn)
    assert seen == [stored]


def test_path_mapping_once_for_the_pack_mediainfo_view(mapped_to_a_subfolder, monkeypatch):
    conn, stored, seen = mapped_to_a_subfolder
    serie = conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status) "
                         "VALUES ('series', 'S', 'Parcial', 'Sin petición')").lastrowid
    season = conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, parent_id, "
                          "season_number) VALUES ('season', 'S - Temporada 1', 'Parcial', 'Sin petición', ?, 1)",
                          (serie,)).lastrowid
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, parent_id, "
                 "season_number, episode_number, path) VALUES ('episode', 'S S01E01', 'Disponible', 'Sin petición', "
                 "?, 1, 1, ?)", (season, stored))
    conn.commit()
    monkeypatch.setattr(source_assistant, "build_editable_nomenclature_fields", lambda *a, **k: {})
    result = season_pack.get_season_episode_mediainfo(season, conn=conn)
    assert seen == [stored]
    assert result["episodes"][0]["report"]["available"] is True


# ---- The upload's integrity step: the mapped path for the file checks, the stored one for MediaInfo ----------------

@pytest.fixture
def integrity_step(mapped_to_a_subfolder, monkeypatch):
    from emuwarez_uploadrr.services import mkv_remux, upload_execution, upload_queue
    failures: list[str] = []
    monkeypatch.setattr(upload_queue, "_fail", lambda job_id, message, **kw: failures.append(message))
    monkeypatch.setattr(upload_queue, "_fuera_de_raices", lambda path, conn: False)
    monkeypatch.setattr(upload_queue, "_check_generic_upload_preconditions", lambda *a, **k: True)
    monkeypatch.setattr(upload_execution, "append_upload_log", lambda *a, **k: None)
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": False})
    media_info_service.forget_summaries()
    return upload_queue, failures


def test_path_mapping_once_for_the_upload_integrity_check(mapped_to_a_subfolder, integrity_step):
    conn, stored, _ = mapped_to_a_subfolder
    upload_queue, failures = integrity_step
    t = upload_queue._Trabajo(job_id=1, conn=conn, job={}, item={"path": stored}, item_id=1, is_season=False,
                              overrides=None, season_overrides={})
    assert upload_queue._paso_comprobar(t) is True
    assert failures == []


def test_path_mapping_once_for_the_season_integrity_check(mapped_to_a_subfolder, integrity_step):
    conn, stored, _ = mapped_to_a_subfolder
    upload_queue, failures = integrity_step
    serie = conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status) "
                         "VALUES ('series', 'S', 'Parcial', 'Sin petición')").lastrowid
    season = conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, parent_id, "
                          "season_number) VALUES ('season', 'S - Temporada 1', 'Parcial', 'Sin petición', ?, 1)",
                          (serie,)).lastrowid
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, parent_id, "
                 "season_number, episode_number, path) VALUES ('episode', 'S S01E01', 'Disponible', 'Sin petición', "
                 "?, 1, 1, ?)", (season, stored))
    conn.commit()
    assert upload_queue._check_season_integrity(1, season, conn=conn) is True
    assert failures == []
